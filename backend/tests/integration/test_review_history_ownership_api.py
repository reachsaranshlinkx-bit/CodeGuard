from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from codeguard.api.dependencies import get_review_history_service
from codeguard.api.identity import (
    GitHubPrincipal,
    require_github_identity,
)
from codeguard.core.config import Settings
from codeguard.db.repositories import (
    AnalysisRepository,
    PullRequestRepository,
    RepositoryRepository,
)
from codeguard.main import create_app
from codeguard.services.review_history import ReviewHistoryService

API_KEY = "test-codeguard-api-key-for-integration-tests"

API_HEADERS = {
    "X-CodeGuard-API-Key": API_KEY,
}

USER_A = GitHubPrincipal(
    github_user_id="123456789",
    github_login="user-a",
)

USER_B = GitHubPrincipal(
    github_user_id="987654321",
    github_login="user-b",
)


def new_sha() -> str:
    """Generate a valid 40-character commit SHA."""
    return f"{uuid4().hex}{uuid4().hex[:8]}"


def create_database_backed_app(
    session_factory: async_sessionmaker[AsyncSession],
    principal: GitHubPrincipal,
) -> FastAPI:
    """Create an API app using the real history service and test identity."""

    app = create_app(
        settings=Settings(
            _env_file=None,
            api_key=SecretStr(API_KEY),
            identity_secret=SecretStr("test-identity-secret-value-at-least-32"),
        )
    )

    # Simulate the authenticated GitHub principal for this test client.
    app.dependency_overrides[require_github_identity] = lambda: principal

    # Use the actual ReviewHistoryService backed by PostgreSQL.
    app.dependency_overrides[get_review_history_service] = lambda: ReviewHistoryService(
        session_factory=session_factory
    )

    return app


async def create_owned_analysis(
    session: AsyncSession,
    pull_request_id,
    *,
    github_user_id: str,
    github_login: str,
):
    """Create a manual analysis owned by a GitHub user."""

    return await AnalysisRepository(session).create(
        pull_request_id=pull_request_id,
        head_sha=new_sha(),
        base_sha=new_sha(),
        repository_owner_login="octocat",
        repository_name="CodeGuard",
        pull_request_title="API ownership isolation test",
        pull_request_html_url=("https://github.com/octocat/CodeGuard/pull/79"),
        trigger_source="manual",
        requester_github_user_id=github_user_id,
        requester_github_login=github_login,
    )


@pytest.mark.postgres
async def test_history_api_enforces_multi_user_ownership(
    postgres_engine: AsyncEngine,
) -> None:
    """Ensure history API responses are isolated by authenticated GitHub user."""

    async with postgres_engine.connect() as connection:
        outer_transaction = await connection.begin()

        session_factory = async_sessionmaker(
            bind=connection,
            class_=AsyncSession,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )

        try:
            # Create isolated PostgreSQL test data.
            async with session_factory() as session:
                async with session.begin():
                    repository = await RepositoryRepository(session).create(
                        github_repository_id=uuid4().int % (2**63 - 1),
                        owner_login="octocat",
                        name=f"CodeGuard-{uuid4().hex[:8]}",
                        private=False,
                        html_url="https://github.com/octocat/CodeGuard",
                    )

                    pull_request = await PullRequestRepository(session).create(
                        repository_id=repository.id,
                        number=79,
                        title="API ownership isolation test",
                        html_url=("https://github.com/octocat/CodeGuard/pull/79"),
                        state="open",
                        head_ref="feature/ownership-test",
                        head_sha=new_sha(),
                        base_ref="main",
                        base_sha=new_sha(),
                    )

                    # User A owns two analyses.
                    user_a_analysis_1 = await create_owned_analysis(
                        session,
                        pull_request.id,
                        github_user_id=USER_A.github_user_id,
                        github_login=USER_A.github_login,
                    )

                    user_a_analysis_2 = await create_owned_analysis(
                        session,
                        pull_request.id,
                        github_user_id=USER_A.github_user_id,
                        github_login=USER_A.github_login,
                    )

                    # User B owns one analysis.
                    user_b_analysis = await create_owned_analysis(
                        session,
                        pull_request.id,
                        github_user_id=USER_B.github_user_id,
                        github_login=USER_B.github_login,
                    )

                    user_a_ids = {
                        str(user_a_analysis_1.id),
                        str(user_a_analysis_2.id),
                    }
                    user_b_id = str(user_b_analysis.id)

            # Create independent API applications for both users.
            app_a = create_database_backed_app(session_factory, USER_A)
            app_b = create_database_backed_app(session_factory, USER_B)

            async with (
                AsyncClient(
                    transport=ASGITransport(app=app_a),
                    base_url="http://testserver",
                ) as client_a,
                AsyncClient(
                    transport=ASGITransport(app=app_b),
                    base_url="http://testserver",
                ) as client_b,
            ):
                # User A can see only their two analyses.
                response_a = await client_a.get(
                    "/api/v1/reviews/history",
                    headers=API_HEADERS,
                )

                # User B can see only their own analysis.
                response_b = await client_b.get(
                    "/api/v1/reviews/history",
                    headers=API_HEADERS,
                )

                assert response_a.status_code == 200
                assert response_b.status_code == 200

                data_a = response_a.json()
                data_b = response_b.json()

                assert data_a["total"] == 2
                assert {item["analysis_id"] for item in data_a["items"]} == user_a_ids

                assert data_b["total"] == 1
                assert {item["analysis_id"] for item in data_b["items"]} == {user_b_id}

                # User A cannot access User B's analysis.
                foreign_a = await client_a.get(
                    f"/api/v1/reviews/history/{user_b_id}",
                    headers=API_HEADERS,
                )

                assert foreign_a.status_code == 404

                # User B cannot access User A's analysis.
                user_a_analysis_id = next(iter(user_a_ids))

                foreign_b = await client_b.get(
                    f"/api/v1/reviews/history/{user_a_analysis_id}",
                    headers=API_HEADERS,
                )

                assert foreign_b.status_code == 404

                # Each user can still access their own analysis.
                own_a = await client_a.get(
                    f"/api/v1/reviews/history/{user_a_analysis_id}",
                    headers=API_HEADERS,
                )

                own_b = await client_b.get(
                    f"/api/v1/reviews/history/{user_b_id}",
                    headers=API_HEADERS,
                )

                assert own_a.status_code == 200
                assert own_b.status_code == 200

                assert own_a.json()["item"]["analysis_id"] == user_a_analysis_id
                assert own_b.json()["item"]["analysis_id"] == user_b_id

            app_a.dependency_overrides.clear()
            app_b.dependency_overrides.clear()

        finally:
            # Roll back all records created by this test.
            if outer_transaction.is_active:
                await outer_transaction.rollback()
