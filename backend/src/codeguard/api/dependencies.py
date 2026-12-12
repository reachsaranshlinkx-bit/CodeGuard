import secrets
from collections.abc import AsyncIterator
from typing import Annotated, cast

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from codeguard.context.repository_context_builder import (
    RepositoryContextBuilder,
)
from codeguard.core.config import Settings, get_settings
from codeguard.github.client import GitHubClient
from codeguard.services.persisted_review_recovery import (
    PersistedReviewRecoveryService,
)
from codeguard.services.pull_request_analyzer import PullRequestAnalyzer
from codeguard.services.review_history import ReviewHistoryService
from codeguard.services.review_workflow import ReviewWorkflowService
from codeguard.services.webhook_review_processor import (
    WebhookReviewProcessor,
)
from codeguard.webhooks.async_queue import (
    AsyncWebhookJobQueueProtocol,
)
from codeguard.webhooks.delivery_store import WebhookDeliveryStore


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Provide a request-scoped async session from the application lifespan."""

    session_factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state,
        "database_session_factory",
        None,
    )
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable.",
        )

    async with session_factory() as session:
        yield session


async def get_github_client(
    settings: Annotated[Settings, Depends(get_settings)],
) -> AsyncIterator[GitHubClient]:
    """Provide a GitHub client and manage its HTTP lifecycle."""

    token = (
        settings.github_token.get_secret_value()
        if settings.github_token is not None
        else None
    )

    client = GitHubClient(token=token)

    try:
        yield client
    finally:
        await client.aclose()


def get_pull_request_analyzer(
    github_client: Annotated[
        GitHubClient,
        Depends(get_github_client),
    ],
) -> PullRequestAnalyzer:
    """Provide a pull request analyzer using the injected GitHub client."""

    return PullRequestAnalyzer(
        github_client=github_client,
        repository_context_builder=RepositoryContextBuilder(github_client),
    )


def get_review_workflow_service(
    request: Request,
    github_client: Annotated[
        GitHubClient,
        Depends(get_github_client),
    ],
    analyzer: Annotated[
        PullRequestAnalyzer,
        Depends(get_pull_request_analyzer),
    ],
) -> ReviewWorkflowService:
    """Provide the database-backed pull request review workflow."""

    session_factory = cast(
        async_sessionmaker[AsyncSession] | None,
        getattr(
            request.app.state,
            "database_session_factory",
            None,
        ),
    )

    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable.",
        )

    return ReviewWorkflowService(
        session_factory=session_factory,
        github_client=github_client,
        analyzer=analyzer,
    )


def get_persisted_review_recovery_service(
    request: Request,
) -> PersistedReviewRecoveryService:
    """Provide the database-backed persisted review recovery service."""

    session_factory = cast(
        async_sessionmaker[AsyncSession] | None,
        getattr(
            request.app.state,
            "database_session_factory",
            None,
        ),
    )

    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable.",
        )

    return PersistedReviewRecoveryService(
        session_factory=session_factory,
    )


def get_review_history_service(
    request: Request,
) -> ReviewHistoryService:
    """Provide the database-backed review history service."""

    session_factory = cast(
        async_sessionmaker[AsyncSession] | None,
        getattr(
            request.app.state,
            "database_session_factory",
            None,
        ),
    )

    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable.",
        )

    return ReviewHistoryService(
        session_factory=session_factory,
    )


def require_api_key(
    settings: Annotated[Settings, Depends(get_settings)],
    provided_api_key: Annotated[
        str | None,
        Header(alias="X-CodeGuard-API-Key"),
    ] = None,
) -> None:
    """Reject requests without the configured CodeGuard API key."""

    configured_api_key = (
        settings.api_key.get_secret_value() if settings.api_key is not None else ""
    )

    # Fail closed when authentication is not configured.
    if not configured_api_key.strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API authentication is not configured.",
        )

    # Reject absent or incorrect credentials.
    if provided_api_key is None or not secrets.compare_digest(
        configured_api_key.encode("utf-8"),
        provided_api_key.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key.",
        )


def get_webhook_delivery_store(
    request: Request,
) -> WebhookDeliveryStore:
    """Provide the application-scoped webhook delivery store."""

    store = getattr(
        request.app.state,
        "webhook_delivery_store",
        None,
    )

    if not isinstance(store, WebhookDeliveryStore):
        raise RuntimeError("Webhook delivery store is not configured.")

    return store


def get_webhook_review_processor(
    workflow_service: Annotated[
        ReviewWorkflowService,
        Depends(get_review_workflow_service),
    ],
    recovery_service: Annotated[
        PersistedReviewRecoveryService,
        Depends(get_persisted_review_recovery_service),
    ],
    github_client: Annotated[
        GitHubClient,
        Depends(get_github_client),
    ],
    settings: Annotated[
        Settings,
        Depends(get_settings),
    ],
) -> WebhookReviewProcessor:
    """Provide the database-backed webhook review processor."""

    return WebhookReviewProcessor(
        workflow_service=workflow_service,
        recovery_service=recovery_service,
        github_client=github_client,
        publishing_enabled=settings.enable_review_publishing,
    )


def get_webhook_job_queue(
    request: Request,
) -> AsyncWebhookJobQueueProtocol:
    """Provide the application-scoped async webhook job queue."""

    queue = getattr(
        request.app.state,
        "webhook_job_queue_port",
        None,
    )

    if not isinstance(queue, AsyncWebhookJobQueueProtocol):
        raise RuntimeError("Async webhook job queue is not configured.")

    return queue
