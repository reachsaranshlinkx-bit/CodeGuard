from __future__ import annotations

import asyncio
import logging
import signal
from collections.abc import Callable
from types import FrameType
from typing import Any, TypeAlias

from sqlalchemy import text

from codeguard.ai.execution_coordinator import AIExecutionCoordinator
from codeguard.ai.factory import (
    AIReviewProviderSelection,
    create_ai_review_provider_selection,
)
from codeguard.ai.operation_repository import AIOperationRepository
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
from codeguard.services.webhook_worker_runtime import (
    build_webhook_job_worker,
    run_webhook_worker,
)
from codeguard.webhooks.postgres_queue import PostgresWebhookJobQueueAdapter
from codeguard.webhooks.schema_migrations import migrate_webhook_database


SignalHandler: TypeAlias = (
    Callable[[int, FrameType | None], Any] | int | signal.Handlers | None
)

logger = logging.getLogger(__name__)


def validate_worker_settings(settings: Settings) -> None:
    """Validate configuration required by the standalone worker."""

    if not settings.webhook_worker_enabled:
        raise RuntimeError(
            "Standalone webhook worker requires CODEGUARD_WEBHOOK_WORKER_ENABLED=true."
        )

    if settings.webhook_job_queue_backend != "postgres":
        raise RuntimeError(
            "Standalone webhook worker requires "
            "CODEGUARD_WEBHOOK_JOB_QUEUE_BACKEND=postgres."
        )

    if settings.database_url is None:
        raise RuntimeError("Standalone webhook worker requires CODEGUARD_DATABASE_URL.")


def install_shutdown_handlers(
    stop_event: asyncio.Event,
) -> dict[signal.Signals, SignalHandler]:
    """Install SIGINT and SIGTERM handlers for graceful shutdown."""

    previous_handlers: dict[signal.Signals, SignalHandler] = {}

    def request_shutdown(
        signum: int,
        _frame: FrameType | None,
    ) -> None:
        logger.info(
            "webhook_worker_shutdown_signal_received",
            extra={"signal_number": signum},
        )
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            previous_handlers[sig] = signal.getsignal(sig)
            signal.signal(sig, request_shutdown)
        except (OSError, ValueError):
            # Signal installation is unavailable outside the main thread
            # or on platforms that do not support the requested signal.
            logger.debug(
                "webhook_worker_signal_handler_unavailable",
                extra={"signal_number": int(sig)},
            )

    return previous_handlers


def restore_shutdown_handlers(
    previous_handlers: dict[signal.Signals, SignalHandler],
) -> None:
    """Restore the process's original signal handlers."""

    for sig, previous_handler in previous_handlers.items():
        try:
            signal.signal(sig, previous_handler)
        except (OSError, ValueError):
            logger.warning(
                "webhook_worker_signal_handler_restore_failed",
                extra={"signal_number": int(sig)},
            )


async def run_worker(settings: Settings | None = None) -> None:
    """Initialize and run the standalone PostgreSQL webhook worker."""

    app_settings = settings or get_settings()
    configure_logging(app_settings.log_level)

    validate_worker_settings(app_settings)

    database_url = app_settings.database_url
    if database_url is None:
        # Defensive check for static analysis and future configuration changes.
        raise RuntimeError("Worker database URL is not configured.")

    database_engine = None
    github_client: GitHubClient | None = None
    provider_selection: AIReviewProviderSelection | None = None

    stop_event = asyncio.Event()
    previous_handlers = install_shutdown_handlers(stop_event)

    try:
        # The operation repository still uses the shared SQLite database.
        # Apply its schema migrations before constructing the repository.
        migrate_webhook_database(app_settings.webhook_database_path)

        # Initialize the PostgreSQL connection and session factory.
        database_engine = create_database_engine(database_url)

        async with database_engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

        session_factory = create_session_factory(database_engine)

        # The standalone worker must always use the PostgreSQL job queue.
        queue = PostgresWebhookJobQueueAdapter(session_factory)

        # This repository is shared with the API through the /data volume.
        operation_repository = AIOperationRepository(
            database_path=app_settings.webhook_database_path,
        )

        token = (
            app_settings.github_token.get_secret_value()
            if app_settings.github_token is not None
            else None
        )
        github_client = GitHubClient(token=token)

        provider_selection = create_ai_review_provider_selection(app_settings)

        worker = build_webhook_job_worker(
            settings=app_settings,
            queue=queue,
            session_factory=session_factory,
            github_client=github_client,
            operation_repository=operation_repository,
            provider_selection=provider_selection,
            coordinator_factory=AIExecutionCoordinator,
            analyzer_factory=PullRequestAnalyzer,
            workflow_service_factory=ReviewWorkflowService,
            recovery_service_factory=PersistedReviewRecoveryService,
            processor_factory=WebhookReviewProcessor,
            worker_factory=WebhookJobWorker,
        )

        logger.info("standalone_webhook_worker_started")

        await run_webhook_worker(
            worker=worker,
            poll_interval_seconds=(app_settings.webhook_worker_poll_interval_seconds),
            stop_event=stop_event,
        )

        logger.info("standalone_webhook_worker_stopped")

    finally:
        # Stop polling before releasing resources.
        stop_event.set()
        restore_shutdown_handlers(previous_handlers)

        # Always attempt to close every initialized resource.
        try:
            if provider_selection is not None:
                await provider_selection.aclose()
        finally:
            try:
                if github_client is not None:
                    await github_client.aclose()
            finally:
                if database_engine is not None:
                    await database_engine.dispose()


def main() -> None:
    """Run CodeGuard's standalone webhook worker process."""

    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
