from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import PullRequest


class PullRequestRepository:
    """Provide asynchronous persistence operations for GitHub pull requests.

    This class does not own transaction boundaries.
    The application service is responsible for committing or rolling back.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, pull_request_id: UUID) -> PullRequest | None:
        """Retrieve a pull request by its internal UUID."""

        return await self._session.get(PullRequest, pull_request_id)

    async def get_by_repository_and_number(
        self,
        repository_id: UUID,
        number: int,
    ) -> PullRequest | None:
        """Retrieve a pull request using its repository UUID and PR number."""

        statement = select(PullRequest).where(
            PullRequest.repository_id == repository_id,
            PullRequest.number == number,
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def get_by_repository(
        self,
        repository_id: UUID,
        *,
        state: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[PullRequest]:
        """List pull requests belonging to a repository.

        Results are ordered by latest GitHub update, with PR number as
        a deterministic secondary sort key.
        """

        if limit < 1:
            raise ValueError("limit must be greater than zero.")

        if offset < 0:
            raise ValueError("offset cannot be negative.")

        statement = select(PullRequest).where(
            PullRequest.repository_id == repository_id
        )

        if state is not None:
            statement = statement.where(PullRequest.state == state)

        statement = (
            statement.order_by(
                PullRequest.github_updated_at.desc().nulls_last(),
                PullRequest.number.desc(),
            )
            .limit(limit)
            .offset(offset)
        )

        result = await self._session.execute(statement)

        return list(result.scalars().all())

    async def create(
        self,
        *,
        repository_id: UUID,
        number: int,
        title: str,
        html_url: str,
        state: str,
        head_ref: str,
        head_sha: str,
        base_ref: str,
        base_sha: str,
        body: str | None = None,
        is_draft: bool = False,
        is_merged: bool | None = None,
        github_created_at: datetime | None = None,
        github_updated_at: datetime | None = None,
    ) -> PullRequest:
        """Create and flush a new pull request record."""

        pull_request = PullRequest(
            repository_id=repository_id,
            number=number,
            title=title,
            body=body,
            html_url=html_url,
            state=state,
            is_draft=is_draft,
            is_merged=is_merged,
            head_ref=head_ref,
            head_sha=head_sha,
            base_ref=base_ref,
            base_sha=base_sha,
            github_created_at=github_created_at,
            github_updated_at=github_updated_at,
        )

        self._session.add(pull_request)

        await self._session.flush()

        return pull_request

    async def update_by_repository_and_number(
        self,
        *,
        repository_id: UUID,
        number: int,
        title: str,
        body: str | None,
        html_url: str,
        state: str,
        is_draft: bool,
        is_merged: bool | None,
        head_ref: str,
        head_sha: str,
        base_ref: str,
        base_sha: str,
        github_created_at: datetime | None,
        github_updated_at: datetime | None,
    ) -> PullRequest | None:
        """Update an existing pull request's GitHub metadata.

        Repository identity and PR number remain immutable.
        Returns None when the pull request does not exist.
        """

        pull_request = await self.get_by_repository_and_number(
            repository_id,
            number,
        )

        if pull_request is None:
            return None

        pull_request.title = title
        pull_request.body = body
        pull_request.html_url = html_url
        pull_request.state = state
        pull_request.is_draft = is_draft
        pull_request.is_merged = is_merged
        pull_request.head_ref = head_ref
        pull_request.head_sha = head_sha
        pull_request.base_ref = base_ref
        pull_request.base_sha = base_sha
        pull_request.github_created_at = github_created_at
        pull_request.github_updated_at = github_updated_at

        await self._session.flush()

        return pull_request
