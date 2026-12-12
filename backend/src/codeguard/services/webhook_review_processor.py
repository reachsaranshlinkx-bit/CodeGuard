from codeguard.github.client import GitHubClient
from codeguard.review.review_publisher import (
    ReviewPublisher,
    ReviewPublishResult,
)
from codeguard.services.persisted_review_recovery import (
    PersistedReviewRecoveryService,
)
from codeguard.services.review_workflow import ReviewWorkflowService


class WebhookReviewProcessor:
    """Orchestrate database-backed pull request review and publishing."""

    def __init__(
        self,
        *,
        workflow_service: ReviewWorkflowService,
        github_client: GitHubClient,
        publishing_enabled: bool,
        recovery_service: PersistedReviewRecoveryService | None = None,
    ) -> None:
        self._workflow_service = workflow_service
        self._github_client = github_client
        self._publishing_enabled = publishing_enabled
        self._recovery_service = recovery_service

    async def process(
        self,
        *,
        owner: str,
        repo: str,
        pull_number: int,
        delivery_id: str | None = None,
    ) -> ReviewPublishResult:
        """Recover or execute a review, then publish it."""

        publisher = ReviewPublisher(
            github_client=self._github_client,
            dry_run=not self._publishing_enabled,
        )

        # Recover existing work before starting another analysis.
        if delivery_id is not None:
            if self._recovery_service is None:
                raise RuntimeError(
                    "Persisted review recovery is not configured "
                    "for webhook deliveries."
                )

            recovered = await self._recovery_service.recover(
                delivery_id=delivery_id,
                owner=owner,
                repo=repo,
                pull_number=pull_number,
            )

            if recovered is not None:
                return await publisher.publish_prepared(
                    report=recovered.report,
                    comments=recovered.comments,
                )

        # No completed review exists: execute the normal workflow.
        workflow_result = await self._workflow_service.execute(
            owner=owner,
            repo=repo,
            pull_number=pull_number,
            trigger_source="webhook",
            delivery_id=delivery_id,
        )

        return await publisher.publish(
            report=workflow_result.report,
            analysis=workflow_result.analysis,
        )
