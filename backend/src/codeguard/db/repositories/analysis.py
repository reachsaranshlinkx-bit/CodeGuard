from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import Analysis, Finding, PullRequest

AnalysisTriggerSource = Literal[
    "manual",
    "webhook",
    "system",
    "legacy",
]


@dataclass(frozen=True, slots=True)
class AnalysisHistoryRecord:
    """A compact historical analysis entry."""

    analysis: Analysis
    pull_number: int
    finding_count: int


class AnalysisRepository:
    """Provide asynchronous persistence operations for PR analyses.

    Transaction ownership remains with the application service.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _validate_github_user_id(value: object) -> None:
        """Validate a numeric GitHub user ID."""

        if (
            not isinstance(value, str)
            or not value.isascii()
            or not value.isdecimal()
            or not 1 <= len(value) <= 20
            or value.startswith("0")
        ):
            raise ValueError("Invalid GitHub user ID.")

    async def get_by_id(self, analysis_id: UUID) -> Analysis | None:
        """Retrieve an analysis by its internal UUID."""

        return await self._session.get(Analysis, analysis_id)

    async def get_by_id_for_requester(
        self,
        analysis_id: UUID,
        *,
        requester_github_user_id: str,
    ) -> Analysis | None:
        """Retrieve an analysis only when it belongs to the requester."""

        if not isinstance(analysis_id, UUID):
            raise ValueError("analysis_id must be a UUID.")

        self._validate_github_user_id(requester_github_user_id)

        statement = select(Analysis).where(
            Analysis.id == analysis_id,
            Analysis.requester_github_user_id == requester_github_user_id,
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def list_recent_for_requester(
        self,
        *,
        requester_github_user_id: str,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[AnalysisHistoryRecord], int]:
        """List recent analyses belonging only to the requester."""

        self._validate_github_user_id(requester_github_user_id)

        if limit < 1:
            raise ValueError("limit must be greater than zero.")

        if offset < 0:
            raise ValueError("offset cannot be negative.")

        count_statement = select(func.count(Analysis.id)).where(
            Analysis.requester_github_user_id == requester_github_user_id
        )

        statement = (
            select(
                Analysis,
                PullRequest.number,
                (
                    select(func.count(Finding.id))
                    .where(Finding.analysis_id == Analysis.id)
                    .correlate(Analysis)
                    .scalar_subquery()
                ).label("finding_count"),
            )
            .join(
                PullRequest,
                PullRequest.id == Analysis.pull_request_id,
            )
            .where(Analysis.requester_github_user_id == requester_github_user_id)
        )

        if status is not None:
            count_statement = count_statement.where(Analysis.status == status)
            statement = statement.where(Analysis.status == status)

        count_result = await self._session.execute(count_statement)
        total = int(count_result.scalar_one())

        statement = (
            statement.order_by(
                Analysis.created_at.desc(),
                Analysis.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )

        result = await self._session.execute(statement)

        records = [
            AnalysisHistoryRecord(
                analysis=analysis,
                pull_number=int(pull_number),
                finding_count=int(finding_count),
            )
            for analysis, pull_number, finding_count in result.all()
        ]

        return records, total

    async def get_by_pull_request(
        self,
        pull_request_id: UUID,
        *,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Analysis]:
        """List historical analyses for a pull request."""

        if limit < 1:
            raise ValueError("limit must be greater than zero.")

        if offset < 0:
            raise ValueError("offset cannot be negative.")

        statement = select(Analysis).where(Analysis.pull_request_id == pull_request_id)

        if status is not None:
            statement = statement.where(Analysis.status == status)

        statement = (
            statement.order_by(
                Analysis.created_at.desc(),
                Analysis.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )

        result = await self._session.execute(statement)

        return list(result.scalars().all())

    async def get_latest_by_pull_request(
        self,
        pull_request_id: UUID,
    ) -> Analysis | None:
        """Retrieve the latest analysis for a pull request."""

        statement = (
            select(Analysis)
            .where(Analysis.pull_request_id == pull_request_id)
            .order_by(
                Analysis.created_at.desc(),
                Analysis.id.desc(),
            )
            .limit(1)
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def list_recent(
        self,
        *,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[AnalysisHistoryRecord], int]:
        """List recent analyses with PR numbers and finding counts."""

        if limit < 1:
            raise ValueError("limit must be greater than zero.")

        if offset < 0:
            raise ValueError("offset cannot be negative.")

        count_statement = select(func.count(Analysis.id))

        statement = select(
            Analysis,
            PullRequest.number,
            (
                select(func.count(Finding.id))
                .where(Finding.analysis_id == Analysis.id)
                .correlate(Analysis)
                .scalar_subquery()
            ).label("finding_count"),
        ).join(
            PullRequest,
            PullRequest.id == Analysis.pull_request_id,
        )

        if status is not None:
            count_statement = count_statement.where(Analysis.status == status)
            statement = statement.where(Analysis.status == status)

        count_result = await self._session.execute(count_statement)
        total = int(count_result.scalar_one())

        statement = (
            statement.order_by(
                Analysis.created_at.desc(),
                Analysis.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )

        result = await self._session.execute(statement)

        records = [
            AnalysisHistoryRecord(
                analysis=analysis,
                pull_number=int(pull_number),
                finding_count=int(finding_count),
            )
            for analysis, pull_number, finding_count in result.all()
        ]

        return records, total

    async def create(
        self,
        *,
        pull_request_id: UUID,
        head_sha: str,
        base_sha: str,
        repository_owner_login: str,
        repository_name: str,
        pull_request_title: str,
        pull_request_html_url: str,
        repository_context: dict[str, object] | None = None,
        requester_github_user_id: str | None = None,
        requester_github_login: str | None = None,
        trigger_source: AnalysisTriggerSource = "legacy",
    ) -> Analysis:
        """Create a new queued analysis."""

        self._validate_requester_identity(
            trigger_source=trigger_source,
            requester_github_user_id=requester_github_user_id,
            requester_github_login=requester_github_login,
        )

        analysis = Analysis(
            pull_request_id=pull_request_id,
            head_sha=head_sha,
            base_sha=base_sha,
            repository_owner_login=repository_owner_login,
            repository_name=repository_name,
            pull_request_title=pull_request_title,
            pull_request_html_url=pull_request_html_url,
            status="queued",
            started_at=None,
            completed_at=None,
            requester_github_user_id=requester_github_user_id,
            requester_github_login=requester_github_login,
            trigger_source=trigger_source,
            files_analyzed=0,
            files_with_unavailable_mapping=[],
            repository_context=repository_context,
        )

        self._session.add(analysis)

        await self._session.flush()

        return analysis

    async def claim_for_execution(
        self,
        analysis_id: UUID,
        *,
        lease_token: UUID,
        lease_seconds: int,
    ) -> Analysis | None:
        """Atomically claim a queued analysis or reclaim an expired lease."""

        if not isinstance(analysis_id, UUID):
            raise ValueError("analysis_id must be a UUID.")

        if not isinstance(lease_token, UUID):
            raise ValueError("lease_token must be a UUID.")

        if (
            isinstance(lease_seconds, bool)
            or not isinstance(lease_seconds, int)
            or lease_seconds <= 0
        ):
            raise ValueError("lease_seconds must be a positive integer.")

        queued_without_lease = (
            (Analysis.status == "queued")
            & Analysis.lease_token.is_(None)
            & Analysis.lease_expires_at.is_(None)
        )

        running_with_expired_lease = (
            (Analysis.status == "running")
            & Analysis.lease_token.is_not(None)
            & Analysis.lease_expires_at.is_not(None)
            & (Analysis.lease_expires_at <= func.now())
        )

        statement = (
            update(Analysis)
            .where(Analysis.id == analysis_id)
            .where(queued_without_lease | running_with_expired_lease)
            .values(
                status="running",
                lease_token=lease_token,
                lease_expires_at=(
                    func.now() + func.make_interval(0, 0, 0, 0, 0, 0, lease_seconds)
                ),
                started_at=func.coalesce(Analysis.started_at, func.now()),
                completed_at=None,
            )
            .returning(Analysis)
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def renew_lease(
        self,
        analysis_id: UUID,
        *,
        lease_token: UUID,
        lease_seconds: int,
    ) -> Analysis | None:
        """Extend an active analysis lease owned by the supplied token."""

        if not isinstance(analysis_id, UUID):
            raise ValueError("analysis_id must be a UUID.")

        if not isinstance(lease_token, UUID):
            raise ValueError("lease_token must be a UUID.")

        if (
            isinstance(lease_seconds, bool)
            or not isinstance(lease_seconds, int)
            or lease_seconds <= 0
        ):
            raise ValueError("lease_seconds must be a positive integer.")

        statement = (
            update(Analysis)
            .where(
                Analysis.id == analysis_id,
                Analysis.status == "running",
                Analysis.lease_token == lease_token,
                Analysis.lease_expires_at.is_not(None),
                Analysis.lease_expires_at > func.now(),
            )
            .values(
                lease_expires_at=(
                    func.now() + func.make_interval(0, 0, 0, 0, 0, 0, lease_seconds)
                ),
            )
            .returning(Analysis)
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def fail_expired_lease(
        self,
        analysis_id: UUID,
    ) -> Analysis | None:
        """Mark an analysis failed only when its execution lease has expired."""

        if not isinstance(analysis_id, UUID):
            raise ValueError("analysis_id must be a UUID.")

        database_now = func.clock_timestamp()

        statement = (
            update(Analysis)
            .where(
                Analysis.id == analysis_id,
                Analysis.status == "running",
                Analysis.lease_token.is_not(None),
                Analysis.lease_expires_at.is_not(None),
                Analysis.lease_expires_at <= database_now,
                Analysis.started_at.is_not(None),
            )
            .values(
                status="failed",
                completed_at=func.greatest(
                    database_now,
                    Analysis.started_at,
                ),
                lease_token=None,
                lease_expires_at=None,
            )
            .returning(Analysis)
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def complete_owned(
        self,
        analysis_id: UUID,
        *,
        lease_token: UUID,
        status: Literal["succeeded", "partial"],
        completed_at: datetime,
        files_analyzed: int,
        ai_review_summary: str | None,
        prepared_review_comments: list[dict[str, object]] | None = None,
        ai_execution_telemetry: dict[str, object] | None,
        repository_context: dict[str, object] | None = None,
        files_with_unavailable_mapping: list[str] | None = None,
    ) -> Analysis | None:
        """Complete an analysis only while the supplied lease is active."""

        if not isinstance(analysis_id, UUID):
            raise ValueError("analysis_id must be a UUID.")

        if not isinstance(lease_token, UUID):
            raise ValueError("lease_token must be a UUID.")

        if status not in {"succeeded", "partial"}:
            raise ValueError("Completion status must be succeeded or partial.")

        if files_analyzed < 0:
            raise ValueError("files_analyzed cannot be negative.")

        statement = (
            update(Analysis)
            .where(
                Analysis.id == analysis_id,
                Analysis.status == "running",
                Analysis.lease_token == lease_token,
                Analysis.lease_expires_at.is_not(None),
                Analysis.lease_expires_at > func.now(),
                Analysis.started_at.is_not(None),
                Analysis.started_at <= completed_at,
            )
            .values(
                status=status,
                completed_at=completed_at,
                files_analyzed=files_analyzed,
                ai_review_summary=ai_review_summary,
                ai_execution_telemetry=ai_execution_telemetry,
                prepared_review_comments=prepared_review_comments,
                lease_token=None,
                lease_expires_at=None,
            )
        )

        if files_with_unavailable_mapping is not None:
            statement = statement.values(
                files_with_unavailable_mapping=files_with_unavailable_mapping
            )

        if repository_context is not None:
            statement = statement.values(repository_context=repository_context)

        result = await self._session.execute(statement.returning(Analysis))

        return result.scalar_one_or_none()

    async def terminate_owned(
        self,
        analysis_id: UUID,
        *,
        lease_token: UUID,
        status: Literal["failed", "cancelled"],
        completed_at: datetime,
    ) -> Analysis | None:
        """Terminate an analysis only while the supplied lease is active."""

        if not isinstance(analysis_id, UUID):
            raise ValueError("analysis_id must be a UUID.")

        if not isinstance(lease_token, UUID):
            raise ValueError("lease_token must be a UUID.")

        if status not in {"failed", "cancelled"}:
            raise ValueError("Termination status must be failed or cancelled.")

        statement = (
            update(Analysis)
            .where(
                Analysis.id == analysis_id,
                Analysis.status == "running",
                Analysis.lease_token == lease_token,
                Analysis.lease_expires_at.is_not(None),
                Analysis.lease_expires_at > func.now(),
                Analysis.started_at.is_not(None),
                Analysis.started_at <= completed_at,
            )
            .values(
                status=status,
                completed_at=completed_at,
                lease_token=None,
                lease_expires_at=None,
            )
            .returning(Analysis)
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def mark_running(
        self,
        analysis_id: UUID,
        *,
        started_at: datetime,
    ) -> Analysis | None:
        """Transition a queued analysis to running."""

        analysis = await self.get_by_id(analysis_id)

        if analysis is None:
            return None

        if analysis.status != "queued":
            raise ValueError(f"Cannot start analysis with status '{analysis.status}'.")

        analysis.status = "running"
        analysis.started_at = started_at
        analysis.completed_at = None

        await self._session.flush()

        return analysis

    async def complete(
        self,
        analysis_id: UUID,
        *,
        status: Literal["succeeded", "partial"],
        completed_at: datetime,
        files_analyzed: int,
        ai_review_summary: str | None,
        prepared_review_comments: list[dict[str, object]] | None = None,
        ai_execution_telemetry: dict[str, object] | None,
        repository_context: dict[str, object] | None = None,
        files_with_unavailable_mapping: list[str] | None = None,
    ) -> Analysis | None:
        """Complete a running analysis successfully or partially."""

        if status not in {"succeeded", "partial"}:
            raise ValueError("Completion status must be succeeded or partial.")

        if files_analyzed < 0:
            raise ValueError("files_analyzed cannot be negative.")

        analysis = await self.get_by_id(analysis_id)

        if analysis is None:
            return None

        if analysis.status != "running":
            raise ValueError(
                f"Cannot complete analysis with status '{analysis.status}'."
            )

        if analysis.started_at is None:
            raise ValueError("Running analysis is missing started_at.")

        if completed_at < analysis.started_at:
            raise ValueError("completed_at cannot precede started_at.")

        analysis.status = status
        analysis.completed_at = completed_at
        analysis.files_analyzed = files_analyzed

        if files_with_unavailable_mapping is not None:
            analysis.files_with_unavailable_mapping = files_with_unavailable_mapping

        analysis.ai_review_summary = ai_review_summary
        analysis.ai_execution_telemetry = ai_execution_telemetry
        analysis.prepared_review_comments = prepared_review_comments
        if repository_context is not None:
            analysis.repository_context = repository_context

        await self._session.flush()

        return analysis

    async def terminate(
        self,
        analysis_id: UUID,
        *,
        status: Literal["failed", "cancelled"],
        completed_at: datetime,
    ) -> Analysis | None:
        """Terminate a queued or running analysis."""

        if status not in {"failed", "cancelled"}:
            raise ValueError("Termination status must be failed or cancelled.")

        analysis = await self.get_by_id(analysis_id)

        if analysis is None:
            return None

        if analysis.status not in {"queued", "running"}:
            raise ValueError(
                f"Cannot terminate analysis with status '{analysis.status}'."
            )

        if analysis.started_at is not None and completed_at < analysis.started_at:
            raise ValueError("completed_at cannot precede started_at.")

        analysis.status = status
        analysis.completed_at = completed_at

        await self._session.flush()

        return analysis

    @staticmethod
    def _validate_requester_identity(
        *,
        trigger_source: AnalysisTriggerSource,
        requester_github_user_id: str | None,
        requester_github_login: str | None,
    ) -> None:
        """Validate the relationship between trigger source and requester."""

        allowed_sources = {"manual", "webhook", "system", "legacy"}

        if trigger_source not in allowed_sources:
            raise ValueError("Invalid analysis trigger source.")

        if (requester_github_user_id is None) != (requester_github_login is None):
            raise ValueError("Requester GitHub ID and login must be supplied together.")

        if trigger_source == "manual":
            if requester_github_user_id is None or requester_github_login is None:
                raise ValueError("Manual analyses require a requester identity.")
        elif requester_github_user_id is not None:
            raise ValueError("Only manual analyses can have a requester identity.")

        if requester_github_user_id is not None:
            AnalysisRepository._validate_github_user_id(requester_github_user_id)

        if requester_github_login is not None:
            if (
                not isinstance(requester_github_login, str)
                or not requester_github_login.isascii()
                or not requester_github_login
                or len(requester_github_login) > 39
                or requester_github_login != requester_github_login.lower()
            ):
                raise ValueError("Invalid GitHub login.")
