from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import Analysis


class AnalysisRepository:
    """Provide asynchronous persistence operations for PR analyses.

    Transaction ownership remains with the application service.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, analysis_id: UUID) -> Analysis | None:
        """Retrieve an analysis by its internal UUID."""

        return await self._session.get(Analysis, analysis_id)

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
    ) -> Analysis:
        """Create a new queued analysis."""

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
            files_analyzed=0,
            files_with_unavailable_mapping=[],
            repository_context=repository_context,
        )

        self._session.add(analysis)

        await self._session.flush()

        return analysis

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
        ai_execution_telemetry: dict[str, object] | None,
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
