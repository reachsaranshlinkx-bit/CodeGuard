from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, create_autospec
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import Analysis
from codeguard.db.repositories import AnalysisRepository


@pytest.fixture
def session() -> AsyncSession:
    return create_autospec(AsyncSession, instance=True)


@pytest.fixture
def analysis_record() -> Analysis:
    return Analysis(
        pull_request_id=uuid4(),
        head_sha="a" * 40,
        base_sha="b" * 40,
        repository_owner_login="example-owner",
        repository_name="example-repository",
        pull_request_title="Example pull request",
        pull_request_html_url="https://github.com/example/repo/pull/42",
        status="queued",
        started_at=None,
        completed_at=None,
        files_analyzed=0,
        files_with_unavailable_mapping=[],
    )


async def test_get_by_id_returns_analysis(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    analysis_id = uuid4()
    session.get.return_value = analysis_record

    repository = AnalysisRepository(session)

    result = await repository.get_by_id(analysis_id)

    assert result is analysis_record
    session.get.assert_awaited_once_with(Analysis, analysis_id)


async def test_get_by_id_returns_none_when_missing(
    session: AsyncSession,
) -> None:
    session.get.return_value = None

    repository = AnalysisRepository(session)

    result = await repository.get_by_id(uuid4())

    assert result is None


async def test_get_by_pull_request_returns_analyses(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    scalar_result = MagicMock()
    scalar_result.all.return_value = [analysis_record]

    query_result = MagicMock()
    query_result.scalars.return_value = scalar_result

    session.execute.return_value = query_result

    repository = AnalysisRepository(session)

    result = await repository.get_by_pull_request(analysis_record.pull_request_id)

    assert result == [analysis_record]
    session.execute.assert_awaited_once()


async def test_get_by_pull_request_rejects_invalid_pagination(
    session: AsyncSession,
) -> None:
    repository = AnalysisRepository(session)

    with pytest.raises(ValueError, match="limit"):
        await repository.get_by_pull_request(uuid4(), limit=0)

    with pytest.raises(ValueError, match="offset"):
        await repository.get_by_pull_request(uuid4(), offset=-1)

    session.execute.assert_not_awaited()


async def test_get_latest_by_pull_request_returns_analysis(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = analysis_record
    session.execute.return_value = query_result

    repository = AnalysisRepository(session)

    result = await repository.get_latest_by_pull_request(
        analysis_record.pull_request_id
    )

    assert result is analysis_record
    session.execute.assert_awaited_once()


async def test_get_latest_by_pull_request_returns_none(
    session: AsyncSession,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None
    session.execute.return_value = query_result

    repository = AnalysisRepository(session)

    result = await repository.get_latest_by_pull_request(uuid4())

    assert result is None


async def test_create_adds_queued_analysis(
    session: AsyncSession,
) -> None:
    repository = AnalysisRepository(session)
    pull_request_id = uuid4()

    result = await repository.create(
        pull_request_id=pull_request_id,
        head_sha="a" * 40,
        base_sha="b" * 40,
        repository_owner_login="example-owner",
        repository_name="example-repository",
        pull_request_title="Example pull request",
        pull_request_html_url="https://github.com/example/repo/pull/42",
        repository_context={"language": "Python"},
    )

    assert result.pull_request_id == pull_request_id
    assert result.status == "queued"
    assert result.started_at is None
    assert result.completed_at is None
    assert result.files_analyzed == 0
    assert result.files_with_unavailable_mapping == []
    assert result.repository_context == {"language": "Python"}

    session.add.assert_called_once_with(result)
    session.flush.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_mark_running_transitions_queued_analysis(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    session.get.return_value = analysis_record

    repository = AnalysisRepository(session)
    started_at = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)

    result = await repository.mark_running(
        uuid4(),
        started_at=started_at,
    )

    assert result is analysis_record
    assert result.status == "running"
    assert result.started_at == started_at
    assert result.completed_at is None

    session.flush.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_mark_running_returns_none_when_missing(
    session: AsyncSession,
) -> None:
    session.get.return_value = None

    repository = AnalysisRepository(session)

    result = await repository.mark_running(
        uuid4(),
        started_at=datetime.now(UTC),
    )

    assert result is None
    session.flush.assert_not_awaited()


async def test_mark_running_rejects_non_queued_analysis(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    analysis_record.status = "running"
    analysis_record.started_at = datetime.now(UTC)
    session.get.return_value = analysis_record

    repository = AnalysisRepository(session)

    with pytest.raises(ValueError, match="Cannot start"):
        await repository.mark_running(
            uuid4(),
            started_at=datetime.now(UTC),
        )

    session.flush.assert_not_awaited()


async def test_complete_transitions_running_analysis(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    started_at = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)
    completed_at = started_at + timedelta(minutes=5)

    analysis_record.status = "running"
    analysis_record.started_at = started_at
    session.get.return_value = analysis_record

    repository = AnalysisRepository(session)

    result = await repository.complete(
        uuid4(),
        status="succeeded",
        completed_at=completed_at,
        files_analyzed=12,
        files_with_unavailable_mapping=["large.bin"],
        ai_review_summary="Review completed.",
        ai_execution_telemetry={"tokens": 1200},
    )

    assert result is analysis_record
    assert result.status == "succeeded"
    assert result.completed_at == completed_at
    assert result.files_analyzed == 12
    assert result.files_with_unavailable_mapping == ["large.bin"]
    assert result.ai_review_summary == "Review completed."
    assert result.ai_execution_telemetry == {"tokens": 1200}

    session.flush.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_complete_rejects_negative_files_analyzed(
    session: AsyncSession,
) -> None:
    repository = AnalysisRepository(session)

    with pytest.raises(ValueError, match="files_analyzed"):
        await repository.complete(
            uuid4(),
            status="succeeded",
            completed_at=datetime.now(UTC),
            files_analyzed=-1,
            ai_review_summary=None,
            ai_execution_telemetry=None,
        )

    session.get.assert_not_awaited()


async def test_complete_rejects_completion_before_start(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    started_at = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)
    analysis_record.status = "running"
    analysis_record.started_at = started_at
    session.get.return_value = analysis_record

    repository = AnalysisRepository(session)

    with pytest.raises(ValueError, match="precede"):
        await repository.complete(
            uuid4(),
            status="partial",
            completed_at=started_at - timedelta(minutes=1),
            files_analyzed=5,
            ai_review_summary=None,
            ai_execution_telemetry=None,
        )

    session.flush.assert_not_awaited()


async def test_terminate_transitions_queued_analysis(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    session.get.return_value = analysis_record
    completed_at = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)

    repository = AnalysisRepository(session)

    result = await repository.terminate(
        uuid4(),
        status="cancelled",
        completed_at=completed_at,
    )

    assert result is analysis_record
    assert result.status == "cancelled"
    assert result.started_at is None
    assert result.completed_at == completed_at

    session.flush.assert_awaited_once()


async def test_terminate_rejects_terminal_analysis(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    analysis_record.status = "succeeded"
    session.get.return_value = analysis_record

    repository = AnalysisRepository(session)

    with pytest.raises(ValueError, match="Cannot terminate"):
        await repository.terminate(
            uuid4(),
            status="failed",
            completed_at=datetime.now(UTC),
        )

    session.flush.assert_not_awaited()


async def test_complete_explicitly_clears_optional_ai_outputs(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    started_at = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)

    analysis_record.status = "running"
    analysis_record.started_at = started_at
    analysis_record.ai_review_summary = "Previous summary"
    analysis_record.ai_execution_telemetry = {"tokens": 100}

    session.get.return_value = analysis_record

    repository = AnalysisRepository(session)

    result = await repository.complete(
        uuid4(),
        status="succeeded",
        completed_at=started_at + timedelta(minutes=5),
        files_analyzed=10,
        ai_review_summary=None,
        ai_execution_telemetry=None,
    )

    assert result is analysis_record
    assert result.ai_review_summary is None
    assert result.ai_execution_telemetry is None

    session.flush.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_complete_persists_repository_context(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    started_at = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)

    analysis_record.status = "running"
    analysis_record.started_at = started_at

    session.get.return_value = analysis_record

    repository = AnalysisRepository(session)

    context = {
        "commit_sha": "b" * 40,
        "is_complete": True,
        "indexed_file_count": 12,
        "tree_truncated": False,
        "file_limit_reached": False,
        "failures": [],
    }

    result = await repository.complete(
        uuid4(),
        status="succeeded",
        completed_at=started_at + timedelta(minutes=5),
        files_analyzed=12,
        ai_review_summary=None,
        ai_execution_telemetry=None,
        repository_context=context,
    )

    assert result is analysis_record
    assert result.repository_context == context

    session.flush.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_complete_persists_prepared_review_comments(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    started_at = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)
    analysis_record.status = "running"
    analysis_record.started_at = started_at
    session.get.return_value = analysis_record

    comments = [
        {
            "path": "src/auth.py",
            "line": 2,
            "side": "RIGHT",
            "body": "Potential unsafe dynamic execution.",
        }
    ]

    repository = AnalysisRepository(session)

    result = await repository.complete(
        uuid4(),
        status="succeeded",
        completed_at=started_at + timedelta(minutes=5),
        files_analyzed=1,
        ai_review_summary=None,
        ai_execution_telemetry=None,
        prepared_review_comments=comments,
    )

    assert result is analysis_record
    assert result.prepared_review_comments == comments
    session.flush.assert_awaited_once()


async def test_complete_persists_empty_prepared_comments(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    started_at = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)
    analysis_record.status = "running"
    analysis_record.started_at = started_at
    session.get.return_value = analysis_record

    repository = AnalysisRepository(session)

    result = await repository.complete(
        uuid4(),
        status="succeeded",
        completed_at=started_at + timedelta(minutes=5),
        files_analyzed=1,
        ai_review_summary=None,
        ai_execution_telemetry=None,
        prepared_review_comments=[],
    )

    assert result is analysis_record
    assert result.prepared_review_comments == []
    assert result.prepared_review_comments is not None
    session.flush.assert_awaited_once()


async def test_claim_for_execution_returns_claimed_analysis(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    analysis_id = uuid4()
    lease_token = uuid4()

    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = analysis_record
    session.execute.return_value = query_result

    repository = AnalysisRepository(session)

    result = await repository.claim_for_execution(
        analysis_id,
        lease_token=lease_token,
        lease_seconds=300,
    )

    assert result is analysis_record
    session.execute.assert_awaited_once()

    statement = session.execute.await_args.args[0]
    assert statement.is_update


async def test_claim_for_execution_returns_none_when_not_claimable(
    session: AsyncSession,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None
    session.execute.return_value = query_result

    repository = AnalysisRepository(session)

    result = await repository.claim_for_execution(
        uuid4(),
        lease_token=uuid4(),
        lease_seconds=300,
    )

    assert result is None
    session.execute.assert_awaited_once()


@pytest.mark.parametrize(
    ("analysis_id", "lease_token", "lease_seconds"),
    [
        ("invalid-id", uuid4(), 300),
        (uuid4(), "invalid-token", 300),
        (uuid4(), uuid4(), 0),
        (uuid4(), uuid4(), -1),
        (uuid4(), uuid4(), True),
        (uuid4(), uuid4(), 1.5),
        (uuid4(), uuid4(), "300"),
    ],
)
async def test_claim_for_execution_rejects_invalid_inputs(
    session: AsyncSession,
    analysis_id: object,
    lease_token: object,
    lease_seconds: object,
) -> None:
    repository = AnalysisRepository(session)

    with pytest.raises(ValueError):
        await repository.claim_for_execution(
            analysis_id,
            lease_token=lease_token,
            lease_seconds=lease_seconds,
        )

    session.execute.assert_not_awaited()


async def test_renew_lease_returns_renewed_analysis(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    analysis_id = uuid4()
    lease_token = uuid4()

    analysis_record.status = "running"
    analysis_record.started_at = datetime.now(UTC)
    analysis_record.lease_token = lease_token
    analysis_record.lease_expires_at = datetime.now(UTC) + timedelta(minutes=5)

    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = analysis_record
    session.execute.return_value = query_result

    repository = AnalysisRepository(session)

    result = await repository.renew_lease(
        analysis_id,
        lease_token=lease_token,
        lease_seconds=300,
    )

    assert result is analysis_record
    session.execute.assert_awaited_once()

    statement = session.execute.await_args.args[0]
    assert statement.is_update


async def test_renew_lease_returns_none_when_lease_is_not_owned(
    session: AsyncSession,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None
    session.execute.return_value = query_result

    repository = AnalysisRepository(session)

    result = await repository.renew_lease(
        uuid4(),
        lease_token=uuid4(),
        lease_seconds=300,
    )

    assert result is None
    session.execute.assert_awaited_once()


@pytest.mark.parametrize(
    ("analysis_id", "lease_token", "lease_seconds"),
    [
        ("invalid-id", uuid4(), 300),
        (uuid4(), "invalid-token", 300),
        (uuid4(), uuid4(), 0),
        (uuid4(), uuid4(), -1),
        (uuid4(), uuid4(), True),
        (uuid4(), uuid4(), 1.5),
        (uuid4(), uuid4(), "300"),
    ],
)
async def test_renew_lease_rejects_invalid_inputs(
    session: AsyncSession,
    analysis_id: object,
    lease_token: object,
    lease_seconds: object,
) -> None:
    repository = AnalysisRepository(session)

    with pytest.raises(ValueError):
        await repository.renew_lease(
            analysis_id,
            lease_token=lease_token,
            lease_seconds=lease_seconds,
        )

    session.execute.assert_not_awaited()


async def test_complete_owned_returns_completed_analysis(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    started_at = datetime.now(UTC)
    lease_token = uuid4()

    analysis_record.status = "running"
    analysis_record.started_at = started_at
    analysis_record.lease_token = lease_token
    analysis_record.lease_expires_at = started_at + timedelta(minutes=5)

    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = analysis_record
    session.execute.return_value = query_result

    repository = AnalysisRepository(session)

    result = await repository.complete_owned(
        uuid4(),
        lease_token=lease_token,
        status="succeeded",
        completed_at=started_at + timedelta(minutes=1),
        files_analyzed=10,
        ai_review_summary="Analysis completed.",
        ai_execution_telemetry=None,
    )

    assert result is analysis_record

    statement = session.execute.await_args.args[0]
    assert statement.is_update

    session.execute.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_complete_owned_returns_none_when_lease_is_not_owned(
    session: AsyncSession,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None
    session.execute.return_value = query_result

    repository = AnalysisRepository(session)

    result = await repository.complete_owned(
        uuid4(),
        lease_token=uuid4(),
        status="succeeded",
        completed_at=datetime.now(UTC),
        files_analyzed=5,
        ai_review_summary=None,
        ai_execution_telemetry=None,
    )

    assert result is None
    session.execute.assert_awaited_once()


@pytest.mark.parametrize(
    ("status", "files_analyzed"),
    [
        ("failed", 1),
        ("cancelled", 1),
        ("succeeded", -1),
        ("partial", -1),
    ],
)
async def test_complete_owned_rejects_invalid_completion_inputs(
    session: AsyncSession,
    status: str,
    files_analyzed: int,
) -> None:
    repository = AnalysisRepository(session)

    with pytest.raises(ValueError):
        await repository.complete_owned(
            uuid4(),
            lease_token=uuid4(),
            status=status,
            completed_at=datetime.now(UTC),
            files_analyzed=files_analyzed,
            ai_review_summary=None,
            ai_execution_telemetry=None,
        )

    session.execute.assert_not_awaited()


async def test_terminate_owned_returns_terminated_analysis(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    started_at = datetime.now(UTC)
    lease_token = uuid4()

    analysis_record.status = "running"
    analysis_record.started_at = started_at
    analysis_record.lease_token = lease_token
    analysis_record.lease_expires_at = started_at + timedelta(minutes=5)

    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = analysis_record
    session.execute.return_value = query_result

    repository = AnalysisRepository(session)

    result = await repository.terminate_owned(
        uuid4(),
        lease_token=lease_token,
        status="failed",
        completed_at=started_at + timedelta(minutes=1),
    )

    assert result is analysis_record

    statement = session.execute.await_args.args[0]
    assert statement.is_update

    session.execute.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_terminate_owned_returns_none_when_lease_is_not_owned(
    session: AsyncSession,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None
    session.execute.return_value = query_result

    repository = AnalysisRepository(session)

    result = await repository.terminate_owned(
        uuid4(),
        lease_token=uuid4(),
        status="cancelled",
        completed_at=datetime.now(UTC),
    )

    assert result is None
    session.execute.assert_awaited_once()


async def test_terminate_owned_rejects_invalid_status(
    session: AsyncSession,
) -> None:
    repository = AnalysisRepository(session)

    with pytest.raises(ValueError, match="Termination status"):
        await repository.terminate_owned(
            uuid4(),
            lease_token=uuid4(),
            status="succeeded",
            completed_at=datetime.now(UTC),
        )

    session.execute.assert_not_awaited()
