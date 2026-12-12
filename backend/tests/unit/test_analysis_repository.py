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


async def test_list_recent_returns_analyses_and_finding_counts(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    count_result = MagicMock()
    count_result.scalar_one.return_value = 2

    list_result = MagicMock()
    list_result.all.return_value = [
        (analysis_record, 79, 1),
    ]

    session.execute.side_effect = [
        count_result,
        list_result,
    ]

    repository = AnalysisRepository(session)

    records, total = await repository.list_recent(
        limit=10,
        offset=0,
    )

    assert total == 2
    assert len(records) == 1

    assert records[0].analysis is analysis_record
    assert records[0].pull_number == 79
    assert records[0].finding_count == 1

    assert session.execute.await_count == 2


async def test_list_recent_returns_empty_history(
    session: AsyncSession,
) -> None:
    count_result = MagicMock()
    count_result.scalar_one.return_value = 0

    list_result = MagicMock()
    list_result.all.return_value = []

    session.execute.side_effect = [
        count_result,
        list_result,
    ]

    repository = AnalysisRepository(session)

    records, total = await repository.list_recent()

    assert records == []
    assert total == 0


async def test_list_recent_rejects_invalid_pagination(
    session: AsyncSession,
) -> None:
    repository = AnalysisRepository(session)

    with pytest.raises(ValueError, match="limit"):
        await repository.list_recent(limit=0)

    with pytest.raises(ValueError, match="offset"):
        await repository.list_recent(offset=-1)

    session.execute.assert_not_awaited()


async def test_list_recent_applies_status_filter_and_pagination(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    analysis_record.status = "succeeded"

    count_result = MagicMock()
    count_result.scalar_one.return_value = 1

    list_result = MagicMock()
    list_result.all.return_value = [
        (analysis_record, 79, 1),
    ]

    session.execute.side_effect = [
        count_result,
        list_result,
    ]

    repository = AnalysisRepository(session)

    records, total = await repository.list_recent(
        status="succeeded",
        limit=10,
        offset=20,
    )

    assert total == 1
    assert len(records) == 1
    assert records[0].pull_number == 79

    # Inspect both SQL statements.
    assert session.execute.await_count == 2

    count_statement = session.execute.await_args_list[0].args[0]
    list_statement = session.execute.await_args_list[1].args[0]

    count_params = count_statement.compile().params
    list_params = list_statement.compile().params

    # Both queries must use the same status filter.
    assert "succeeded" in count_params.values()
    assert "succeeded" in list_params.values()

    # The results query must apply pagination.
    assert 10 in list_params.values()
    assert 20 in list_params.values()

    # Verify deterministic ordering.
    sql = str(list_statement.compile()).upper()
    order_clause = sql.split("ORDER BY", 1)[1].split("LIMIT", 1)[0]

    assert "CREATED_AT DESC" in order_clause
    assert "ID DESC" in order_clause


async def test_get_by_id_for_requester_filters_by_requester(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    analysis_id = uuid4()
    requester_id = "123456789"

    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = analysis_record
    session.execute.return_value = query_result

    repository = AnalysisRepository(session)

    result = await repository.get_by_id_for_requester(
        analysis_id,
        requester_github_user_id=requester_id,
    )

    assert result is analysis_record

    statement = session.execute.await_args.args[0]
    params = statement.compile().params

    assert analysis_id in params.values()
    assert requester_id in params.values()

    session.execute.assert_awaited_once()


async def test_list_recent_for_requester_filters_by_requester(
    session: AsyncSession,
    analysis_record: Analysis,
) -> None:
    requester_id = "123456789"

    count_result = MagicMock()
    count_result.scalar_one.return_value = 1

    list_result = MagicMock()
    list_result.all.return_value = [
        (analysis_record, 79, 2),
    ]

    session.execute.side_effect = [
        count_result,
        list_result,
    ]

    repository = AnalysisRepository(session)

    records, total = await repository.list_recent_for_requester(
        requester_github_user_id=requester_id,
        status="succeeded",
        limit=10,
        offset=0,
    )

    assert total == 1
    assert len(records) == 1
    assert records[0].analysis is analysis_record
    assert records[0].pull_number == 79
    assert records[0].finding_count == 2

    count_statement = session.execute.await_args_list[0].args[0]
    list_statement = session.execute.await_args_list[1].args[0]

    count_params = count_statement.compile().params
    list_params = list_statement.compile().params

    assert requester_id in count_params.values()
    assert requester_id in list_params.values()

    assert "succeeded" in count_params.values()
    assert "succeeded" in list_params.values()

    assert 10 in list_params.values()

    session.execute.assert_awaited()


@pytest.mark.parametrize(
    "requester_id",
    [
        "",
        "abc",
        "１２３",
        "1" * 21,
        123456789,
    ],
)
async def test_list_recent_for_requester_rejects_invalid_github_id(
    session: AsyncSession,
    requester_id: object,
) -> None:
    repository = AnalysisRepository(session)

    with pytest.raises(ValueError, match="Invalid GitHub user ID"):
        await repository.list_recent_for_requester(
            requester_github_user_id=requester_id,
        )

    session.execute.assert_not_awaited()


async def test_create_manual_analysis_persists_requester_identity(
    session: AsyncSession,
) -> None:
    repository = AnalysisRepository(session)

    result = await repository.create(
        pull_request_id=uuid4(),
        head_sha="a" * 40,
        base_sha="b" * 40,
        repository_owner_login="example-owner",
        repository_name="example-repository",
        pull_request_title="Example pull request",
        pull_request_html_url="https://github.com/example/repo/pull/42",
        requester_github_user_id="123456789",
        requester_github_login="example-user",
        trigger_source="manual",
    )

    assert result.requester_github_user_id == "123456789"
    assert result.requester_github_login == "example-user"
    assert result.trigger_source == "manual"

    session.add.assert_called_once_with(result)
    session.flush.assert_awaited_once()


@pytest.mark.parametrize(
    "github_user_id",
    [
        "0",
        "012345",
    ],
)
def test_validate_github_user_id_rejects_leading_zero(
    github_user_id: str,
) -> None:
    with pytest.raises(ValueError, match="Invalid GitHub user ID"):
        AnalysisRepository._validate_github_user_id(github_user_id)


def test_validate_github_user_id_accepts_positive_numeric_id() -> None:
    AnalysisRepository._validate_github_user_id("987654321")
