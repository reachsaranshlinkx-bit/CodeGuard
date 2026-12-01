from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from codeguard.db.mappers import (
    map_persisted_review_comments,
    map_persisted_review_report,
)
from codeguard.db.models import AIReviewAssessment, Finding
from codeguard.db.repositories import (
    AIReviewAssessmentRepository,
    AnalysisRepository,
    FindingRepository,
    PullRequestRepository,
    WebhookReviewDeliveryRepository,
)
from codeguard.review.comment_models import InlineReviewComment
from codeguard.review.finding_models import ReviewReport

_PAGE_SIZE = 100


@dataclass(frozen=True, slots=True)
class RecoveredReview:
    """A completed review reconstructed from persisted database records."""

    analysis_id: UUID
    status: Literal["succeeded", "partial"]
    report: ReviewReport
    comments: tuple[InlineReviewComment, ...]


class ReviewAnalysisInProgressError(RuntimeError):
    """Raised when the delivery already has an active analysis."""


class PersistedReviewRecoveryService:
    """Recover completed PR reviews associated with GitHub deliveries."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def recover(
        self,
        *,
        delivery_id: str,
        owner: str,
        repo: str,
        pull_number: int,
    ) -> RecoveredReview | None:
        """Recover a previously completed review for a webhook delivery.

        Returns None when no association exists or its analysis failed
        or was cancelled. Raises when the analysis is still active or
        persisted data cannot be safely reconstructed.
        """

        if not owner or not owner.strip():
            raise ValueError("Repository owner must not be empty.")

        if not repo or not repo.strip():
            raise ValueError("Repository name must not be empty.")

        if (
            isinstance(pull_number, bool)
            or not isinstance(pull_number, int)
            or pull_number < 1
        ):
            raise ValueError("pull_number must be a positive integer.")

        async with self._session_factory() as session:
            async with session.begin():
                delivery_repository = WebhookReviewDeliveryRepository(session)
                analysis_repository = AnalysisRepository(session)
                pull_request_repository = PullRequestRepository(session)
                finding_repository = FindingRepository(session)
                assessment_repository = AIReviewAssessmentRepository(session)

                association = await delivery_repository.get_by_delivery_id(delivery_id)

                if association is None:
                    return None

                analysis = await analysis_repository.get_by_id(association.analysis_id)

                if analysis is None:
                    raise RuntimeError(
                        "Webhook delivery references a missing analysis."
                    )

                pull_request = await pull_request_repository.get_by_id(
                    analysis.pull_request_id
                )

                if pull_request is None:
                    raise RuntimeError(
                        "Persisted analysis references a missing pull request."
                    )

                # Validate that this delivery belongs to the requested target.
                if (
                    analysis.repository_owner_login.casefold()
                    != owner.strip().casefold()
                    or analysis.repository_name.casefold() != repo.strip().casefold()
                    or pull_request.number != pull_number
                ):
                    raise ValueError(
                        "Webhook delivery target does not match the persisted analysis."
                    )

                # Queued analyses are still treated as active.
                if analysis.status == "queued":
                    raise ReviewAnalysisInProgressError(
                        f"Analysis {analysis.id} is still queued."
                    )

                # A running analysis must have a valid lease.
                if analysis.status == "running":
                    if (
                        analysis.lease_token is None
                        or analysis.lease_expires_at is None
                    ):
                        raise ReviewAnalysisInProgressError(
                            f"Analysis {analysis.id} has incomplete lease metadata."
                        )

                    expired_analysis = await analysis_repository.fail_expired_lease(
                        analysis.id
                    )

                    if expired_analysis is None:
                        raise ReviewAnalysisInProgressError(
                            f"Analysis {analysis.id} still has an active lease."
                        )

                    return None

                # Failed or cancelled analyses can be retried separately.
                if analysis.status in {"failed", "cancelled"}:
                    return None

                # Narrow the persisted status to the supported recovery states.
                recovered_status: Literal["succeeded", "partial"]

                if analysis.status == "succeeded":
                    recovered_status = "succeeded"
                elif analysis.status == "partial":
                    recovered_status = "partial"
                else:
                    raise ValueError(
                        f"Unsupported persisted analysis status: {analysis.status!r}."
                    )

                # Retrieve all persisted findings and AI assessments.
                findings = await self._load_all_findings(
                    finding_repository,
                    analysis.id,
                )

                assessments = await self._load_all_assessments(
                    assessment_repository,
                    analysis.id,
                )

                # Reconstruct the historical review report.
                report = map_persisted_review_report(
                    analysis=analysis,
                    pull_request=pull_request,
                    findings=findings,
                    ai_assessments=assessments,
                )

                # Reconstruct the exact previously prepared GitHub comments.
                comments = map_persisted_review_comments(
                    analysis.prepared_review_comments
                )

                return RecoveredReview(
                    analysis_id=analysis.id,
                    status=recovered_status,
                    report=report,
                    comments=comments,
                )

    @staticmethod
    async def _load_all_findings(
        repository: FindingRepository,
        analysis_id: UUID,
    ) -> list[Finding]:
        """Load every persisted finding using bounded pagination."""

        records: list[Finding] = []
        offset = 0

        while True:
            page = await repository.get_by_analysis(
                analysis_id,
                limit=_PAGE_SIZE,
                offset=offset,
            )

            records.extend(page)

            if len(page) < _PAGE_SIZE:
                return records

            offset += len(page)

    @staticmethod
    async def _load_all_assessments(
        repository: AIReviewAssessmentRepository,
        analysis_id: UUID,
    ) -> list[AIReviewAssessment]:
        """Load every persisted AI assessment using bounded pagination."""

        records: list[AIReviewAssessment] = []
        offset = 0

        while True:
            page = await repository.get_by_analysis(
                analysis_id,
                limit=_PAGE_SIZE,
                offset=offset,
            )

            records.extend(page)

            if len(page) < _PAGE_SIZE:
                return records

            offset += len(page)
