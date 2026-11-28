from unittest.mock import MagicMock, create_autospec
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import AIReviewAssessment
from codeguard.db.repositories import AIReviewAssessmentRepository


@pytest.fixture
def session() -> AsyncSession:
    return create_autospec(AsyncSession, instance=True)


@pytest.fixture
def assessment_record() -> AIReviewAssessment:
    return AIReviewAssessment(
        analysis_id=uuid4(),
        candidate_index=0,
        title="Potential SQL injection",
        severity="high",
        confidence="high",
        file_path="src/example.py",
        line_number=42,
        problem="User input may reach a SQL query.",
        evidence="cursor.execute(query)",
        why_it_matters="Untrusted input may alter the query.",
        suggested_fix="Use parameterized queries.",
        recommended_validation="Add a SQL injection regression test.",
        evidence_match_status="matched",
        evidence_match_reason="exact_match",
        location_reason="location_valid",
    )


async def test_get_by_id_returns_assessment(
    session: AsyncSession,
    assessment_record: AIReviewAssessment,
) -> None:
    assessment_id = uuid4()
    session.get.return_value = assessment_record

    repository = AIReviewAssessmentRepository(session)

    result = await repository.get_by_id(assessment_id)

    assert result is assessment_record
    session.get.assert_awaited_once_with(
        AIReviewAssessment,
        assessment_id,
    )


async def test_get_by_id_returns_none_when_missing(
    session: AsyncSession,
) -> None:
    session.get.return_value = None

    repository = AIReviewAssessmentRepository(session)

    result = await repository.get_by_id(uuid4())

    assert result is None


async def test_get_by_analysis_and_candidate_index_returns_assessment(
    session: AsyncSession,
    assessment_record: AIReviewAssessment,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = assessment_record
    session.execute.return_value = query_result

    repository = AIReviewAssessmentRepository(session)

    result = await repository.get_by_analysis_and_candidate_index(
        assessment_record.analysis_id,
        0,
    )

    assert result is assessment_record
    session.execute.assert_awaited_once()


async def test_get_by_analysis_and_candidate_index_returns_none(
    session: AsyncSession,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None
    session.execute.return_value = query_result

    repository = AIReviewAssessmentRepository(session)

    result = await repository.get_by_analysis_and_candidate_index(
        uuid4(),
        49,
    )

    assert result is None


async def test_get_by_analysis_returns_assessments(
    session: AsyncSession,
    assessment_record: AIReviewAssessment,
) -> None:
    scalar_result = MagicMock()
    scalar_result.all.return_value = [assessment_record]

    query_result = MagicMock()
    query_result.scalars.return_value = scalar_result

    session.execute.return_value = query_result

    repository = AIReviewAssessmentRepository(session)

    result = await repository.get_by_analysis(assessment_record.analysis_id)

    assert result == [assessment_record]
    session.execute.assert_awaited_once()


async def test_get_by_analysis_returns_empty_list(
    session: AsyncSession,
) -> None:
    scalar_result = MagicMock()
    scalar_result.all.return_value = []

    query_result = MagicMock()
    query_result.scalars.return_value = scalar_result

    session.execute.return_value = query_result

    repository = AIReviewAssessmentRepository(session)

    result = await repository.get_by_analysis(uuid4())

    assert result == []


async def test_get_by_analysis_rejects_invalid_pagination(
    session: AsyncSession,
) -> None:
    repository = AIReviewAssessmentRepository(session)

    with pytest.raises(ValueError, match="limit"):
        await repository.get_by_analysis(uuid4(), limit=0)

    with pytest.raises(ValueError, match="offset"):
        await repository.get_by_analysis(uuid4(), offset=-1)

    session.execute.assert_not_awaited()


async def test_get_by_evidence_status_returns_assessments(
    session: AsyncSession,
    assessment_record: AIReviewAssessment,
) -> None:
    scalar_result = MagicMock()
    scalar_result.all.return_value = [assessment_record]

    query_result = MagicMock()
    query_result.scalars.return_value = scalar_result

    session.execute.return_value = query_result

    repository = AIReviewAssessmentRepository(session)

    result = await repository.get_by_evidence_status(
        assessment_record.analysis_id,
        "matched",
    )

    assert result == [assessment_record]
    session.execute.assert_awaited_once()


async def test_create_adds_and_flushes_assessment(
    session: AsyncSession,
) -> None:
    repository = AIReviewAssessmentRepository(session)

    result = await repository.create(
        analysis_id=uuid4(),
        candidate_index=0,
        title="Potential SQL injection",
        severity="high",
        confidence="high",
        file_path="src/example.py",
        line_number=42,
        problem="User input may reach a SQL query.",
        evidence="cursor.execute(query)",
        why_it_matters="Untrusted input may alter the query.",
        suggested_fix="Use parameterized queries.",
        recommended_validation="Add a regression test.",
        evidence_match_status="matched",
        evidence_match_reason="exact_match",
        location_reason="location_valid",
    )

    assert result.candidate_index == 0
    assert result.evidence_match_status == "matched"
    assert result.evidence_match_reason == "exact_match"
    assert result.location_reason == "location_valid"

    session.add.assert_called_once_with(result)
    session.flush.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_create_many_adds_and_flushes_assessments(
    session: AsyncSession,
    assessment_record: AIReviewAssessment,
) -> None:
    repository = AIReviewAssessmentRepository(session)

    result = await repository.create_many([assessment_record])

    assert result == [assessment_record]
    session.add_all.assert_called_once_with([assessment_record])
    session.flush.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_create_many_returns_empty_list_without_database_calls(
    session: AsyncSession,
) -> None:
    repository = AIReviewAssessmentRepository(session)

    result = await repository.create_many([])

    assert result == []
    session.add_all.assert_not_called()
    session.flush.assert_not_awaited()
