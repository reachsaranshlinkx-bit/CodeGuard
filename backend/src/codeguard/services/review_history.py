from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from codeguard.db.mappers import map_persisted_review_report
from codeguard.db.models import AIReviewAssessment, Finding
from codeguard.db.repositories import (
    AIReviewAssessmentRepository,
    AnalysisRepository,
    FindingRepository,
    PullRequestRepository,
)
from codeguard.db.repositories.analysis import AnalysisHistoryRecord
from codeguard.review.finding_models import ReviewReport

_PAGE_SIZE = 100


@dataclass(frozen=True, slots=True)
class ReviewHistoryItem:
    """Compact summary of one historical analysis."""

    analysis_id: UUID
    owner: str
    repo: str
    pull_number: int
    title: str
    html_url: str
    head_sha: str
    status: str
    files_analyzed: int
    total_findings: int
    created_at: datetime
    completed_at: datetime | None


@dataclass(frozen=True, slots=True)
class ReviewHistoryPage:
    """Paginated historical analysis results."""

    items: tuple[ReviewHistoryItem, ...]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True, slots=True)
class ReviewHistoryDetail:
    """Historical analysis metadata and its reconstructed report."""

    item: ReviewHistoryItem
    report: ReviewReport | None


class ReviewHistoryService:
    """Read persisted pull-request analysis history."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def list_recent(
        self,
        *,
        requester_github_user_id: str,
        limit: int = 20,
        offset: int = 0,
        status: str | None = None,
    ) -> ReviewHistoryPage:
        """Return recent analysis summaries using bounded pagination."""

        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit must be an integer.")

        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100.")

        if isinstance(offset, bool) or not isinstance(offset, int):
            raise ValueError("offset must be an integer.")

        if offset < 0:
            raise ValueError("offset cannot be negative.")

        async with self._session_factory() as session:
            async with session.begin():
                repository = AnalysisRepository(session)

                records, total = await repository.list_recent_for_requester(
                    requester_github_user_id=requester_github_user_id,
                    status=status,
                    limit=limit,
                    offset=offset,
                )

                items = tuple(self._map_history_record(record) for record in records)

        return ReviewHistoryPage(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_detail(
        self,
        analysis_id: UUID,
        *,
        requester_github_user_id: str,
    ) -> ReviewHistoryDetail | None:
        """Retrieve a historical analysis and reconstruct its report."""

        if not isinstance(analysis_id, UUID):
            raise ValueError("analysis_id must be a UUID.")

        async with self._session_factory() as session:
            async with session.begin():
                analysis_repository = AnalysisRepository(session)
                pull_request_repository = PullRequestRepository(session)
                finding_repository = FindingRepository(session)
                assessment_repository = AIReviewAssessmentRepository(session)

                analysis = await analysis_repository.get_by_id_for_requester(
                    analysis_id,
                    requester_github_user_id=requester_github_user_id,
                )

                if analysis is None:
                    return None

                pull_request = await pull_request_repository.get_by_id(
                    analysis.pull_request_id
                )

                if pull_request is None:
                    raise RuntimeError("Analysis references a missing pull request.")

                findings = await self._load_all_findings(
                    finding_repository,
                    analysis.id,
                )

                item = ReviewHistoryItem(
                    analysis_id=analysis.id,
                    owner=analysis.repository_owner_login,
                    repo=analysis.repository_name,
                    pull_number=pull_request.number,
                    title=analysis.pull_request_title,
                    html_url=analysis.pull_request_html_url,
                    head_sha=analysis.head_sha,
                    status=analysis.status,
                    files_analyzed=analysis.files_analyzed,
                    total_findings=len(findings),
                    created_at=analysis.created_at,
                    completed_at=analysis.completed_at,
                )

                # Reports can only be reconstructed for completed analyses.
                if analysis.status not in {"succeeded", "partial"}:
                    return ReviewHistoryDetail(
                        item=item,
                        report=None,
                    )

                assessments = await self._load_all_assessments(
                    assessment_repository,
                    analysis.id,
                )

                report = map_persisted_review_report(
                    analysis=analysis,
                    pull_request=pull_request,
                    findings=findings,
                    ai_assessments=assessments,
                )

                return ReviewHistoryDetail(
                    item=item,
                    report=report,
                )

    @staticmethod
    def _map_history_record(
        record: AnalysisHistoryRecord,
    ) -> ReviewHistoryItem:
        """Convert a repository result into a history summary."""

        analysis = record.analysis

        return ReviewHistoryItem(
            analysis_id=analysis.id,
            owner=analysis.repository_owner_login,
            repo=analysis.repository_name,
            pull_number=record.pull_number,
            title=analysis.pull_request_title,
            html_url=analysis.pull_request_html_url,
            head_sha=analysis.head_sha,
            status=analysis.status,
            files_analyzed=analysis.files_analyzed,
            total_findings=record.finding_count,
            created_at=analysis.created_at,
            completed_at=analysis.completed_at,
        )

    @staticmethod
    async def _load_all_findings(
        repository: FindingRepository,
        analysis_id: UUID,
    ) -> list[Finding]:
        """Load all findings using bounded pagination."""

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
        """Load all AI assessments using bounded pagination."""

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
