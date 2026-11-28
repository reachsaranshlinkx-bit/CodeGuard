from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import Repository


class RepositoryRepository:
    """Provide asynchronous persistence operations for GitHub repositories.

    This class does not own transaction boundaries.
    The application service is responsible for committing or rolling back.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, repository_id: UUID) -> Repository | None:
        """Retrieve a repository by its internal UUID."""

        return await self._session.get(Repository, repository_id)

    async def get_by_github_repository_id(
        self,
        github_repository_id: int,
    ) -> Repository | None:
        """Retrieve a repository by its GitHub repository ID."""

        statement = select(Repository).where(
            Repository.github_repository_id == github_repository_id
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def create(
        self,
        *,
        github_repository_id: int,
        owner_login: str,
        name: str,
        private: bool,
        html_url: str,
        description: str | None = None,
        default_branch: str | None = None,
        language: str | None = None,
        github_created_at: datetime | None = None,
        github_updated_at: datetime | None = None,
    ) -> Repository:
        """Create and flush a new repository record.

        Unique constraint violations are allowed to propagate to the
        application service, which owns transaction handling.
        """

        repository = Repository(
            github_repository_id=github_repository_id,
            owner_login=owner_login,
            name=name,
            private=private,
            html_url=html_url,
            description=description,
            default_branch=default_branch,
            language=language,
            github_created_at=github_created_at,
            github_updated_at=github_updated_at,
        )

        self._session.add(repository)

        await self._session.flush()

        return repository

    async def update_by_github_repository_id(
        self,
        *,
        github_repository_id: int,
        owner_login: str,
        name: str,
        private: bool,
        html_url: str,
        description: str | None,
        default_branch: str | None,
        language: str | None,
        github_created_at: datetime | None,
        github_updated_at: datetime | None,
    ) -> Repository | None:
        """Update existing GitHub repository metadata.

        Returns None when the repository does not exist.
        The GitHub repository ID remains immutable.
        """

        repository = await self.get_by_github_repository_id(github_repository_id)

        if repository is None:
            return None

        repository.owner_login = owner_login
        repository.name = name
        repository.private = private
        repository.html_url = html_url
        repository.description = description
        repository.default_branch = default_branch
        repository.language = language
        repository.github_created_at = github_created_at
        repository.github_updated_at = github_updated_at

        await self._session.flush()

        return repository
