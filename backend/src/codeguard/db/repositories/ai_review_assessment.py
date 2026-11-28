from collections.abc import Sequence
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import AIReviewAssessment

EvidenceMatchStatus = Literal["matched", "mismatched", "unverifiable"]

EvidenceMatchReason = Literal[
    "exact_match",
    "content_mismatch",
    "location_invalid",
    "location_unverifiable",
]

LocationReason = Literal[
    "location_valid",
    "file_not_found",
    "source_retrieval_failed",
    "source_omitted",
    "incomplete_snapshot",
    "unsupported_file_type",
    "line_out_of_range",
    "commit_mismatch",
]


class AIReviewAssessmentRepository:
    """Provide asynchronous persistence operations for AI review assessments.

    Transaction ownership remains with the application service.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(
        self,
        assessment_id: UUID,
    ) -> AIReviewAssessment | None:
        """Retrieve an assessment by its internal UUID."""

        return await self._session.get(AIReviewAssessment, assessment_id)

    async def get_by_analysis_and_candidate_index(
        self,
        analysis_id: UUID,
        candidate_index: int,
    ) -> AIReviewAssessment | None:
        """Retrieve an assessment using its analysis and candidate index."""

        statement = select(AIReviewAssessment).where(
            AIReviewAssessment.analysis_id == analysis_id,
            AIReviewAssessment.candidate_index == candidate_index,
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def get_by_analysis(
        self,
        analysis_id: UUID,
        *,
        evidence_match_status: EvidenceMatchStatus | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AIReviewAssessment]:
        """List AI assessments for an analysis."""

        if limit < 1:
            raise ValueError("limit must be greater than zero.")

        if offset < 0:
            raise ValueError("offset cannot be negative.")

        statement = select(AIReviewAssessment).where(
            AIReviewAssessment.analysis_id == analysis_id
        )

        if evidence_match_status is not None:
            statement = statement.where(
                AIReviewAssessment.evidence_match_status == evidence_match_status
            )

        statement = (
            statement.order_by(AIReviewAssessment.candidate_index.asc())
            .limit(limit)
            .offset(offset)
        )

        result = await self._session.execute(statement)

        return list(result.scalars().all())

    async def get_by_evidence_status(
        self,
        analysis_id: UUID,
        evidence_match_status: EvidenceMatchStatus,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AIReviewAssessment]:
        """Retrieve assessments matching an evidence verification status."""

        return await self.get_by_analysis(
            analysis_id,
            evidence_match_status=evidence_match_status,
            limit=limit,
            offset=offset,
        )

    async def create(
        self,
        *,
        analysis_id: UUID,
        candidate_index: int,
        title: str,
        severity: str,
        confidence: str,
        file_path: str,
        line_number: int,
        problem: str,
        evidence: str,
        why_it_matters: str,
        suggested_fix: str,
        recommended_validation: str,
        evidence_match_status: EvidenceMatchStatus,
        evidence_match_reason: EvidenceMatchReason,
        location_reason: LocationReason | None = None,
    ) -> AIReviewAssessment:
        """Create and flush an AI review assessment."""

        assessment = AIReviewAssessment(
            analysis_id=analysis_id,
            candidate_index=candidate_index,
            title=title,
            severity=severity,
            confidence=confidence,
            file_path=file_path,
            line_number=line_number,
            problem=problem,
            evidence=evidence,
            why_it_matters=why_it_matters,
            suggested_fix=suggested_fix,
            recommended_validation=recommended_validation,
            evidence_match_status=evidence_match_status,
            evidence_match_reason=evidence_match_reason,
            location_reason=location_reason,
        )

        self._session.add(assessment)

        await self._session.flush()

        return assessment

    async def create_many(
        self,
        assessments: Sequence[AIReviewAssessment],
    ) -> list[AIReviewAssessment]:
        """Add multiple prepared assessments and flush them together.

        The caller prepares the model instances. This method does not
        commit the transaction.
        """

        if not assessments:
            return []

        records = list(assessments)

        self._session.add_all(records)

        await self._session.flush()

        return records
