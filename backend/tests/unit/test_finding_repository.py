from unittest.mock import MagicMock, create_autospec
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import Finding
from codeguard.db.repositories import FindingRepository


@pytest.fixture
def session() -> AsyncSession:
    return create_autospec(AsyncSession, instance=True)


@pytest.fixture
def finding_record() -> Finding:
    return Finding(
        analysis_id=uuid4(),
        fingerprint="a" * 64,
        rule_id="PY001",
        title="Unsafe operation",
        severity="high",
        confidence="high",
        message="Unsafe operation detected.",
        description="The operation may expose the application to risk.",
        file_path="src/example.py",
        line_number=42,
        cwe="CWE-89",
        evidence="cursor.execute(query)",
        remediation="Use parameterized queries.",
        references=["https://cwe.mitre.org/data/definitions/89.html"],
    )


async def test_get_by_id_returns_finding(
    session: AsyncSession,
    finding_record: Finding,
) -> None:
    finding_id = uuid4()
    session.get.return_value = finding_record

    repository = FindingRepository(session)

    result = await repository.get_by_id(finding_id)

    assert result is finding_record
    session.get.assert_awaited_once_with(Finding, finding_id)


async def test_get_by_id_returns_none_when_missing(
    session: AsyncSession,
) -> None:
    session.get.return_value = None

    repository = FindingRepository(session)

    result = await repository.get_by_id(uuid4())

    assert result is None


async def test_get_by_analysis_and_fingerprint_returns_finding(
    session: AsyncSession,
    finding_record: Finding,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = finding_record
    session.execute.return_value = query_result

    repository = FindingRepository(session)

    result = await repository.get_by_analysis_and_fingerprint(
        finding_record.analysis_id,
        finding_record.fingerprint,
    )

    assert result is finding_record
    session.execute.assert_awaited_once()


async def test_get_by_analysis_and_fingerprint_returns_none(
    session: AsyncSession,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None
    session.execute.return_value = query_result

    repository = FindingRepository(session)

    result = await repository.get_by_analysis_and_fingerprint(
        uuid4(),
        "b" * 64,
    )

    assert result is None


async def test_get_by_analysis_returns_findings(
    session: AsyncSession,
    finding_record: Finding,
) -> None:
    scalar_result = MagicMock()
    scalar_result.all.return_value = [finding_record]

    query_result = MagicMock()
    query_result.scalars.return_value = scalar_result

    session.execute.return_value = query_result

    repository = FindingRepository(session)

    result = await repository.get_by_analysis(finding_record.analysis_id)

    assert result == [finding_record]
    session.execute.assert_awaited_once()


async def test_get_by_analysis_returns_empty_list(
    session: AsyncSession,
) -> None:
    scalar_result = MagicMock()
    scalar_result.all.return_value = []

    query_result = MagicMock()
    query_result.scalars.return_value = scalar_result

    session.execute.return_value = query_result

    repository = FindingRepository(session)

    result = await repository.get_by_analysis(uuid4())

    assert result == []


async def test_get_by_analysis_rejects_invalid_pagination(
    session: AsyncSession,
) -> None:
    repository = FindingRepository(session)

    with pytest.raises(ValueError, match="limit"):
        await repository.get_by_analysis(uuid4(), limit=0)

    with pytest.raises(ValueError, match="offset"):
        await repository.get_by_analysis(uuid4(), offset=-1)

    session.execute.assert_not_awaited()


async def test_get_by_severity_filters_findings(
    session: AsyncSession,
    finding_record: Finding,
) -> None:
    scalar_result = MagicMock()
    scalar_result.all.return_value = [finding_record]

    query_result = MagicMock()
    query_result.scalars.return_value = scalar_result

    session.execute.return_value = query_result

    repository = FindingRepository(session)

    result = await repository.get_by_severity(
        finding_record.analysis_id,
        "high",
    )

    assert result == [finding_record]
    session.execute.assert_awaited_once()


async def test_create_adds_and_flushes_finding(
    session: AsyncSession,
) -> None:
    repository = FindingRepository(session)

    result = await repository.create(
        analysis_id=uuid4(),
        fingerprint="a" * 64,
        rule_id="PY001",
        title="Unsafe operation",
        severity="high",
        confidence="high",
        message="Unsafe operation detected.",
        description="Potential security issue.",
        file_path="src/example.py",
        line_number=42,
        cwe="CWE-89",
        evidence="cursor.execute(query)",
        remediation="Use parameterized queries.",
        references=["https://example.com/reference"],
    )

    assert result.fingerprint == "a" * 64
    assert result.severity == "high"
    assert result.confidence == "high"
    assert result.line_number == 42
    assert result.references == ["https://example.com/reference"]

    session.add.assert_called_once_with(result)
    session.flush.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_create_many_adds_and_flushes_findings(
    session: AsyncSession,
    finding_record: Finding,
) -> None:
    repository = FindingRepository(session)

    result = await repository.create_many([finding_record])

    assert result == [finding_record]
    session.add_all.assert_called_once_with([finding_record])
    session.flush.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_create_many_returns_empty_list_without_database_calls(
    session: AsyncSession,
) -> None:
    repository = FindingRepository(session)

    result = await repository.create_many([])

    assert result == []
    session.add_all.assert_not_called()
    session.flush.assert_not_awaited()
