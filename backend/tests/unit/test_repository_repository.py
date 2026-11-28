from datetime import UTC, datetime
from unittest.mock import MagicMock, create_autospec
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import Repository
from codeguard.db.repositories import RepositoryRepository


@pytest.fixture
def session() -> AsyncSession:
    return create_autospec(AsyncSession, instance=True)


@pytest.fixture
def repository_record() -> Repository:
    return Repository(
        github_repository_id=123456789,
        owner_login="example-owner",
        name="example-repository",
        private=False,
        html_url="https://github.com/example-owner/example-repository",
        description="Example repository",
        default_branch="main",
        language="Python",
        github_created_at=datetime(2025, 1, 1, tzinfo=UTC),
        github_updated_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


async def test_get_by_id_returns_repository(
    session: AsyncSession,
    repository_record: Repository,
) -> None:
    repository_id = uuid4()
    session.get.return_value = repository_record

    repository = RepositoryRepository(session)

    result = await repository.get_by_id(repository_id)

    assert result is repository_record

    session.get.assert_awaited_once_with(
        Repository,
        repository_id,
    )


async def test_get_by_id_returns_none_when_missing(
    session: AsyncSession,
) -> None:
    session.get.return_value = None

    repository = RepositoryRepository(session)

    result = await repository.get_by_id(uuid4())

    assert result is None


async def test_get_by_github_repository_id_returns_repository(
    session: AsyncSession,
    repository_record: Repository,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = repository_record
    session.execute.return_value = query_result

    repository = RepositoryRepository(session)

    result = await repository.get_by_github_repository_id(123456789)

    assert result is repository_record
    session.execute.assert_awaited_once()


async def test_get_by_github_repository_id_returns_none_when_missing(
    session: AsyncSession,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None
    session.execute.return_value = query_result

    repository = RepositoryRepository(session)

    result = await repository.get_by_github_repository_id(999999999)

    assert result is None


async def test_create_adds_and_flushes_repository(
    session: AsyncSession,
) -> None:
    repository = RepositoryRepository(session)

    result = await repository.create(
        github_repository_id=123456789,
        owner_login="example-owner",
        name="example-repository",
        private=False,
        html_url="https://github.com/example-owner/example-repository",
        description="Example repository",
        default_branch="main",
        language="Python",
    )

    assert result.github_repository_id == 123456789
    assert result.owner_login == "example-owner"
    assert result.name == "example-repository"
    assert result.private is False
    assert result.default_branch == "main"

    session.add.assert_called_once_with(result)
    session.flush.assert_awaited_once()


async def test_update_changes_repository_metadata(
    session: AsyncSession,
    repository_record: Repository,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = repository_record
    session.execute.return_value = query_result

    repository = RepositoryRepository(session)

    updated_time = datetime(2026, 11, 28, tzinfo=UTC)

    result = await repository.update_by_github_repository_id(
        github_repository_id=123456789,
        owner_login="new-owner",
        name="updated-repository",
        private=True,
        html_url="https://github.com/new-owner/updated-repository",
        description="Updated description",
        default_branch="develop",
        language="Python",
        github_created_at=None,
        github_updated_at=updated_time,
    )

    assert result is repository_record
    assert result.owner_login == "new-owner"
    assert result.name == "updated-repository"
    assert result.private is True
    assert result.description == "Updated description"
    assert result.default_branch == "develop"
    assert result.github_updated_at == updated_time

    session.flush.assert_awaited_once()


async def test_update_returns_none_when_repository_missing(
    session: AsyncSession,
) -> None:
    query_result = MagicMock()
    query_result.scalar_one_or_none.return_value = None
    session.execute.return_value = query_result

    repository = RepositoryRepository(session)

    result = await repository.update_by_github_repository_id(
        github_repository_id=999999999,
        owner_login="example-owner",
        name="example-repository",
        private=False,
        html_url="https://github.com/example-owner/example-repository",
        description=None,
        default_branch=None,
        language=None,
        github_created_at=None,
        github_updated_at=None,
    )

    assert result is None
    session.flush.assert_not_awaited()
