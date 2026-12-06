from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from codeguard.ai.execution_coordinator import AIExecutionCoordinator
from codeguard.ai.factory import AIReviewProviderSelection
from codeguard.ai.operation_repository import AIOperationRepository
from codeguard.context.repository_context_builder import (
    RepositoryContextBuilder,
)
from codeguard.core.config import Settings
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
from codeguard.webhooks.async_queue import AsyncWebhookJobQueueProtocol

logger = logging.getLogger(__name__)


def build_webhook_job_worker(
    *,
    settings: Settings,
    queue: AsyncWebhookJobQueueProtocol,
    session_factory: async_sessionmaker[AsyncSession],
    github_client: GitHubClient,
    operation_repository: AIOperationRepository,
    provider_selection: AIReviewProviderSelection | None,
    coordinator_factory: Callable[..., AIExecutionCoordinator],
    analyzer_factory: Callable[..., PullRequestAnalyzer],
    workflow_service_factory: Callable[..., ReviewWorkflowService],
    recovery_service_factory: Callable[..., PersistedReviewRecoveryService],
    processor_factory: Callable[..., WebhookReviewProcessor],
    worker_factory: Callable[..., WebhookJobWorker],
) -> WebhookJobWorker:
    """Build the complete webhook review worker from injected dependencies."""

    ai_execution_coordinator = (
        coordinator_factory(
            provider_selection=provider_selection,
            repository=operation_repository,
        )
        if provider_selection is not None
        else None
    )

    analyzer = analyzer_factory(
        github_client=github_client,
        repository_context_builder=RepositoryContextBuilder(
            github_client,
        ),
        ai_execution_coordinator=ai_execution_coordinator,
    )

    workflow_service = workflow_service_factory(
        session_factory=session_factory,
        github_client=github_client,
        analyzer=analyzer,
    )

    recovery_service = recovery_service_factory(
        session_factory=session_factory,
    )

    processor = processor_factory(
        workflow_service=workflow_service,
        recovery_service=recovery_service,
        github_client=github_client,
        publishing_enabled=settings.enable_review_publishing,
    )

    return worker_factory(
        queue=queue,
        processor=processor,
        max_attempts=settings.webhook_worker_max_attempts,
        retry_delay_seconds=settings.webhook_worker_retry_delay_seconds,
    )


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
