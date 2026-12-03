import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from codeguard.ai.execution_coordinator import AIExecutionCoordinator
from codeguard.ai.factory import (
    AIReviewProviderSelection,
    create_ai_review_provider_selection,
)
from codeguard.ai.operation_repository import AIOperationRepository
from codeguard.api.v1.health import router as health_router
from codeguard.api.v1.reviews import router as reviews_router
from codeguard.api.v1.webhooks import router as webhooks_router
from codeguard.context.repository_context_builder import (
    RepositoryContextBuilder,
)
from codeguard.core.config import Settings, get_settings
from codeguard.core.logging_config import configure_logging
from codeguard.db.database import create_database_engine, create_session_factory
from codeguard.github.client import GitHubClient
from codeguard.services.persisted_review_recovery import (
    PersistedReviewRecoveryService,
)
from codeguard.services.pull_request_analyzer import PullRequestAnalyzer
from codeguard.services.review_workflow import ReviewWorkflowService
from codeguard.services.webhook_job_worker import WebhookJobWorker
from codeguard.services.webhook_review_processor import (
    WebhookReviewProcessor,
)
from codeguard.webhooks.async_queue import (
    SQLiteWebhookJobQueueAdapter,
)
from codeguard.webhooks.delivery_store import WebhookDeliveryStore
from codeguard.webhooks.job_queue import WebhookJobQueue
from codeguard.webhooks.postgres_queue import (
    PostgresWebhookJobQueueAdapter,
)
from codeguard.webhooks.schema_migrations import migrate_webhook_database

logger = logging.getLogger(__name__)


async def run_webhook_worker(
    *,
    worker: WebhookJobWorker,
    poll_interval_seconds: int,
    stop_event: asyncio.Event,
) -> None:
    """Poll the queue and process available webhook jobs."""

    while not stop_event.is_set():
        try:
            job_claimed = await worker.run_once()
        except Exception:
            logger.exception("webhook_worker_iteration_failed")
            job_claimed = False

        if not job_claimed:
            try:
                await asyncio.wait_for(
                    stop_event.wait(),
                    timeout=poll_interval_seconds,
                )
            except TimeoutError:
                continue


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the CodeGuard FastAPI application."""

    app_settings = settings or get_settings()

    configure_logging(app_settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Manage database, background worker, and GitHub client lifecycles."""

        app.state.database_engine = None
        app.state.database_session_factory = None
        app.state.webhook_worker = None

        database_engine: AsyncEngine | None = None
        github_client: GitHubClient | None = None
        worker_task: asyncio.Task[None] | None = None
        stop_event: asyncio.Event | None = None
        provider_selection: AIReviewProviderSelection | None = None

        try:
            if (
                app_settings.webhook_job_queue_backend == "postgres"
                and app_settings.database_url is None
            ):
                logger.error("postgres_webhook_queue_requires_database")
                raise RuntimeError(
                    "PostgreSQL webhook job queue requires CODEGUARD_DATABASE_URL."
                )
            if app_settings.database_url is not None:
                try:
                    database_engine = create_database_engine(
                        app_settings.database_url,
                    )
                    app.state.database_engine = database_engine
                    session_factory = create_session_factory(database_engine)
                    app.state.database_session_factory = session_factory
                    async with database_engine.connect() as connection:
                        await connection.execute(text("SELECT 1"))
                except Exception:
                    logger.error("database_initialization_failed")
                    raise RuntimeError("Database initialization failed.") from None
            if app_settings.webhook_job_queue_backend == "postgres":
                session_factory = app.state.database_session_factory

                if session_factory is None:
                    raise RuntimeError(
                        "PostgreSQL webhook job queue requires "
                        "an initialized database session factory."
                    )

                app.state.webhook_job_queue_port = PostgresWebhookJobQueueAdapter(
                    session_factory
                )

                logger.info("postgres_webhook_job_queue_initialized")

            if not app_settings.webhook_worker_enabled:
                logger.info("webhook_worker_disabled")
                yield
                return

            session_factory = app.state.database_session_factory

            if session_factory is None:
                logger.error("webhook_worker_requires_database")
                raise RuntimeError(
                    "Database is required when webhook worker is enabled."
                )

            token = (
                app_settings.github_token.get_secret_value()
                if app_settings.github_token is not None
                else None
            )
            github_client = GitHubClient(token=token)
            stop_event = asyncio.Event()

            provider_selection = create_ai_review_provider_selection(app_settings)
            ai_execution_coordinator = (
                AIExecutionCoordinator(
                    provider_selection=provider_selection,
                    repository=app.state.ai_operation_repository,
                )
                if provider_selection is not None
                else None
            )

            analyzer = PullRequestAnalyzer(
                github_client=github_client,
                repository_context_builder=RepositoryContextBuilder(
                    github_client,
                ),
                ai_execution_coordinator=ai_execution_coordinator,
            )

            workflow_service = ReviewWorkflowService(
                session_factory=session_factory,
                github_client=github_client,
                analyzer=analyzer,
            )

            recovery_service = PersistedReviewRecoveryService(
                session_factory=session_factory,
            )

            processor = WebhookReviewProcessor(
                workflow_service=workflow_service,
                recovery_service=recovery_service,
                github_client=github_client,
                publishing_enabled=app_settings.enable_review_publishing,
            )

            worker = WebhookJobWorker(
                queue=app.state.webhook_job_queue_port,
                processor=processor,
                max_attempts=app_settings.webhook_worker_max_attempts,
                retry_delay_seconds=app_settings.webhook_worker_retry_delay_seconds,
            )

            app.state.webhook_worker = worker

            worker_task = asyncio.create_task(
                run_webhook_worker(
                    worker=worker,
                    poll_interval_seconds=(
                        app_settings.webhook_worker_poll_interval_seconds
                    ),
                    stop_event=stop_event,
                ),
                name="codeguard-webhook-worker",
            )

            logger.info("webhook_worker_started")
            yield

        finally:
            try:
                if stop_event is not None:
                    stop_event.set()
                if worker_task is not None:
                    await worker_task
                    logger.info("webhook_worker_stopped")
            finally:
                try:
                    if provider_selection is not None:
                        await provider_selection.aclose()
                finally:
                    try:
                        if github_client is not None:
                            await github_client.aclose()
                    finally:
                        app.state.webhook_worker = None
                        app.state.database_session_factory = None
                        app.state.database_engine = None
                        if database_engine is not None:
                            try:
                                await database_engine.dispose()
                            except Exception:
                                logger.error("database_engine_disposal_failed")
                                raise RuntimeError(
                                    "Database shutdown failed."
                                ) from None

    is_production = app_settings.environment == "production"

    app = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        description=app_settings.app_description,
        debug=app_settings.debug,
        lifespan=lifespan,
        docs_url=None if is_production else "/docs",
        redoc_url=None if is_production else "/redoc",
        openapi_url=None if is_production else "/openapi.json",
    )

    migrate_webhook_database(app_settings.webhook_database_path)

    app.state.ai_operation_repository = AIOperationRepository(
        database_path=app_settings.webhook_database_path,
    )

    app.state.webhook_delivery_store = WebhookDeliveryStore(
        database_path=app_settings.webhook_database_path,
    )

    if app_settings.webhook_job_queue_backend == "sqlite":
        app.state.webhook_job_queue = WebhookJobQueue(
            database_path=app_settings.webhook_database_path,
        )

        app.state.webhook_job_queue_port = SQLiteWebhookJobQueueAdapter(
            app.state.webhook_job_queue,
        )
    else:
        app.state.webhook_job_queue = None
        app.state.webhook_job_queue_port = None

    # These statements must be outside the if/else branches.
    app.state.webhook_worker = None
    app.state.database_engine = None
    app.state.database_session_factory = None

    app.dependency_overrides[get_settings] = lambda: app_settings

    app.include_router(health_router)
    app.include_router(reviews_router)
    app.include_router(webhooks_router)

    logger.info(
        "application_created",
        extra={
            "environment": app_settings.environment,
        },
    )

    return app


# This must be at column 1.
app = create_app()
