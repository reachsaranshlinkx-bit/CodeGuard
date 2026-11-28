from datetime import UTC, datetime
from unittest.mock import MagicMock, create_autospec
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import PullRequest
from codeguard.db.repositories import PullRequestRepository


@pytest.fixture
def session() -> AsyncSession:
    return create_autospec(AsyncSession, instance=True)


@pytest.fixture
def pull_request_record() -> PullRequest:
    return PullRequest(
        repository_id=uuid4(),
        number=42,
        title="Example pull request",
        body="Example description",
        html_url="https://github.com/example/repo/pull/42",
        state="open",
        is_draft=False,
        is_merged=False,
        head_ref="feature/example",
        head_sha="a" * 40,
        base_ref="main",
        base_sha="b" * 40,
        github_created_at=datetime(2026, 1, 1, tzinfo=UTC),
        github_updated_at=datetime(2026, 1, 2, tzinfo=UTC),
    )


async def test_get_by_id_returns_pull_request(
    session: AsyncSession,
    pull_request_record: PullRequest,
) -> None:
    pull_request_id = uuid4()
    session.get.return_value = pull_request_record

    repository = PullRequestRepository(session)

    result = await repository.get_by_id(pull_request_id)

    assert result is pull_request_record
    session.get.assert_awaited_once_with(PullRequest, pull_request_id)


async def test_get_by_id_returns_none_when_missing(
    session: AsyncSession,
) -> None:
    session.get.return_value = None

    repository = PullRequestRepository(session)

    result = await repository.get_by_id(uuid4())

    assert result is None


async def test_get_by_repository_and_number_returns_pull_request(
    session: AsyncSession,
    pull_request_record: PullRequest,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = pull_request_record
    session.execute.return_value = query_result

    repository = PullRequestRepository(session)

    result = await repository.get_by_repository_and_number(
        pull_request_record.repository_id,
        42,
    )

    assert result is pull_request_record
    session.execute.assert_awaited_once()


async def test_get_by_repository_and_number_returns_none_when_missing(
    session: AsyncSession,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None
    session.execute.return_value = query_result

    repository = PullRequestRepository(session)

    result = await repository.get_by_repository_and_number(uuid4(), 999)

    assert result is None


async def test_get_by_repository_returns_pull_requests(
    session: AsyncSession,
    pull_request_record: PullRequest,
) -> None:
    scalar_result = MagicMock()
    scalar_result.all.return_value = [pull_request_record]

    query_result = MagicMock()
    query_result.scalars.return_value = scalar_result

    session.execute.return_value = query_result

    repository = PullRequestRepository(session)

    result = await repository.get_by_repository(pull_request_record.repository_id)

    assert result == [pull_request_record]
    session.execute.assert_awaited_once()


async def test_get_by_repository_returns_empty_list(
    session: AsyncSession,
) -> None:
    scalar_result = MagicMock()
    scalar_result.all.return_value = []

    query_result = MagicMock()
    query_result.scalars.return_value = scalar_result

    session.execute.return_value = query_result

    repository = PullRequestRepository(session)

    result = await repository.get_by_repository(uuid4())

    assert result == []


async def test_get_by_repository_rejects_invalid_pagination(
    session: AsyncSession,
) -> None:
    repository = PullRequestRepository(session)

    with pytest.raises(ValueError, match="limit"):
        await repository.get_by_repository(uuid4(), limit=0)

    with pytest.raises(ValueError, match="offset"):
        await repository.get_by_repository(uuid4(), offset=-1)

    session.execute.assert_not_awaited()


async def test_create_adds_and_flushes_pull_request(
    session: AsyncSession,
) -> None:
    repository = PullRequestRepository(session)
    repository_id = uuid4()

    result = await repository.create(
        repository_id=repository_id,
        number=42,
        title="Example pull request",
        html_url="https://github.com/example/repo/pull/42",
        state="open",
        head_ref="feature/example",
        head_sha="a" * 40,
        base_ref="main",
        base_sha="b" * 40,
    )

    assert result.repository_id == repository_id
    assert result.number == 42
    assert result.state == "open"
    assert result.is_draft is False
    assert result.is_merged is None

    session.add.assert_called_once_with(result)
    session.flush.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_update_changes_pull_request_metadata(
    session: AsyncSession,
    pull_request_record: PullRequest,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = pull_request_record
    session.execute.return_value = query_result

    repository = PullRequestRepository(session)

    updated_time = datetime(2026, 11, 28, tzinfo=UTC)

    result = await repository.update_by_repository_and_number(
        repository_id=pull_request_record.repository_id,
        number=42,
        title="Updated pull request",
        body=None,
        html_url="https://github.com/example/repo/pull/42",
        state="closed",
        is_draft=False,
        is_merged=True,
        head_ref="feature/updated",
        head_sha="c" * 40,
        base_ref="main",
        base_sha="d" * 40,
        github_created_at=None,
        github_updated_at=updated_time,
    )

    assert result is pull_request_record
    assert result.title == "Updated pull request"
    assert result.body is None
    assert result.state == "closed"
    assert result.is_merged is True
    assert result.head_sha == "c" * 40
    assert result.base_sha == "d" * 40
    assert result.github_updated_at == updated_time

    session.flush.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_update_returns_none_when_pull_request_missing(
    session: AsyncSession,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None
    session.execute.return_value = query_result

    repository = PullRequestRepository(session)

    result = await repository.update_by_repository_and_number(
        repository_id=uuid4(),
        number=999,
        title="Example pull request",
        body=None,
        html_url="https://github.com/example/repo/pull/999",
        state="open",
        is_draft=False,
        is_merged=None,
        head_ref="feature/example",
        head_sha="a" * 40,
        base_ref="main",
        base_sha="b" * 40,
        github_created_at=None,
        github_updated_at=None,
    )

    assert result is None
    session.flush.assert_not_awaited()
