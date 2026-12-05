from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

import codeguard.main as main
from codeguard.ai.contracts import AIFindingCandidate, AIReviewResult
from codeguard.ai.factory import AIReviewProviderSelection
from codeguard.ai.mock_provider import MockAIReviewProvider
from codeguard.core.config import Settings
from codeguard.db.models import (
    AIReviewAssessment,
    Analysis,
    Finding,
    PullRequest,
    Repository,
    WebhookJobRecord,
    WebhookReviewDelivery,
)
from codeguard.github.schemas import (
    GitHubGitCommit,
    GitHubPullRequest,
    GitHubPullRequestFile,
    GitHubRepository,
    GitHubRepositoryTree,
)
from codeguard.services.persisted_review_recovery import (
    PersistedReviewRecoveryService,
)
from codeguard.services.review_workflow import ReviewWorkflowService
from codeguard.services.webhook_review_processor import WebhookReviewProcessor
from codeguard.webhooks.postgres_queue import (
    PostgresWebhookJobQueueAdapter,
)

SECRET = "test-m15-real-worker-webhook-secret"


class EndToEndFakeGitHubClient:
    """Provide deterministic GitHub data without network requests."""

    def __init__(
        self,
        *,
        owner: str,
        repo: str,
        pull_number: int,
        repository_id: int,
        head_sha: str,
        base_sha: str,
        tree_sha: str,
        file_sha: str,
        source: str,
    ) -> None:
        self.owner = owner
        self.repo = repo
        self.pull_number = pull_number
        self.head_sha = head_sha
        self.tree_sha = tree_sha
        self.source = source

        self.closed = False
        self.file_content_calls: list[tuple[str, str, str, str]] = []
        self.review_lookup_calls: list[tuple[str, str, int]] = []
        self.review_creation_calls: list[tuple[str, str, int]] = []

        self.repository = GitHubRepository.model_validate(
            {
                "id": repository_id,
                "name": repo,
                "full_name": f"{owner}/{repo}",
                "private": False,
                "html_url": f"https://github.com/{owner}/{repo}",
                "description": "M15 end-to-end integration test",
                "default_branch": "main",
                "owner": {"login": owner, "id": 123456},
                "language": "Python",
                "created_at": datetime(2025, 1, 1, tzinfo=UTC),
                "updated_at": datetime(2025, 1, 2, tzinfo=UTC),
            }
        )

        self.pull_request = GitHubPullRequest.model_validate(
            {
                "url": (
                    f"https://api.github.com/repos/{owner}/{repo}/pulls/{pull_number}"
                ),
                "html_url": (f"https://github.com/{owner}/{repo}/pull/{pull_number}"),
                "number": pull_number,
                "state": "open",
                "title": "M15 mock AI review integration",
                "body": "End-to-end background worker test.",
                "draft": False,
                "merged": False,
                "base": {"ref": "main", "sha": base_sha},
                "head": {"ref": "feature/m15-test", "sha": head_sha},
            }
        )

        self.changed_files = [
            GitHubPullRequestFile.model_validate(
                {
                    "sha": file_sha,
                    "filename": "src/auth.py",
                    "status": "modified",
                    "additions": 1,
                    "deletions": 1,
                    "changes": 2,
                    "patch": (
                        "@@ -1,2 +1,2 @@\n"
                        " def authenticate(value):\n"
                        "-    return value\n"
                        "+    return eval(value)\n"
                    ),
                }
            )
        ]

        self.commit = GitHubGitCommit.model_validate(
            {
                "sha": head_sha,
                "tree": {
                    "sha": tree_sha,
                    "url": (
                        f"https://api.github.com/repos/{owner}/{repo}"
                        f"/git/trees/{tree_sha}"
                    ),
                },
            }
        )

        self.tree = GitHubRepositoryTree.model_validate(
            {
                "sha": tree_sha,
                "truncated": False,
                "tree": [
                    {
                        "path": "src/auth.py",
                        "mode": "100644",
                        "type": "blob",
                        "sha": file_sha,
                        "size": len(source.encode("utf-8")),
                    }
                ],
            }
        )

    async def get_repository(
        self,
        owner: str,
        repo: str,
    ) -> GitHubRepository:
        assert (owner, repo) == (self.owner, self.repo)
        return self.repository

    async def get_pull_request(
        self,
        owner: str,
        repo: str,
        pull_number: int,
    ) -> GitHubPullRequest:
        assert (owner, repo, pull_number) == (
            self.owner,
            self.repo,
            self.pull_number,
        )
        return self.pull_request

    async def get_all_pull_request_files(
        self,
        owner: str,
        repo: str,
        pull_number: int,
    ) -> list[GitHubPullRequestFile]:
        assert (owner, repo, pull_number) == (
            self.owner,
            self.repo,
            self.pull_number,
        )
        return self.changed_files

    async def get_git_commit(
        self,
        owner: str,
        repo: str,
        commit_sha: str,
    ) -> GitHubGitCommit:
        assert (owner, repo, commit_sha) == (
            self.owner,
            self.repo,
            self.head_sha,
        )
        return self.commit

    async def get_repository_tree(
        self,
        owner: str,
        repo: str,
        tree_sha: str,
        *,
        recursive: bool = True,
    ) -> GitHubRepositoryTree:
        assert (owner, repo, tree_sha) == (
            self.owner,
            self.repo,
            self.tree_sha,
        )
        assert recursive is True
        return self.tree

    async def get_file_content(
        self,
        owner: str,
        repo: str,
        path: str,
        ref: str,
    ) -> str:
        assert (owner, repo, path, ref) == (
            self.owner,
            self.repo,
            "src/auth.py",
            self.head_sha,
        )
        self.file_content_calls.append((owner, repo, path, ref))
        return self.source

    async def get_all_pull_request_reviews(
        self,
        owner: str,
        repo: str,
        pull_number: int,
    ) -> list[dict[str, object]]:
        self.review_lookup_calls.append((owner, repo, pull_number))
        return []

    async def create_pull_request_review(
        self,
        owner: str,
        repo: str,
        pull_number: int,
        commit_id: str,
        body: str,
        comments: list[dict[str, object]],
    ) -> dict[str, object]:
        self.review_creation_calls.append((owner, repo, pull_number))
        raise AssertionError("Dry-run execution must never create a GitHub review.")

    async def aclose(self) -> None:
        self.closed = True


async def test_signed_postgres_webhook_runs_real_mock_ai_review_e2e(
    postgres_engine: AsyncEngine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise the real worker, processor, AI analyzer and PostgreSQL workflow."""

    owner = "codeguard-m15-test"
    repo = f"repository-{uuid4().hex[:10]}"
    pull_number = int(uuid4().int % 1_000_000) + 1

    repository_id = int(uuid4().int % (2**62)) + 1
    head_sha = uuid4().hex + uuid4().hex[:8]
    base_sha = uuid4().hex + uuid4().hex[:8]
    tree_sha = uuid4().hex + uuid4().hex[:8]
    file_sha = uuid4().hex + uuid4().hex[:8]

    delivery_id = f"m15-real-worker-{uuid4().hex}"

    source = "def authenticate(value):\n    return eval(value)\n"

    candidate = AIFindingCandidate(
        title="Potential unsafe dynamic execution",
        severity="high",
        confidence="high",
        file_path="src/auth.py",
        line_number=2,
        problem="The function evaluates its input as code.",
        evidence="    return eval(value)",
        why_it_matters="Untrusted input could execute arbitrary code.",
        suggested_fix="Replace eval with a constrained parser.",
        recommended_validation="Test that executable input is rejected.",
    )

    mock_result = AIReviewResult(
        summary="M15 mock AI review completed successfully.",
        findings=(candidate,),
    )

    session_factory = async_sessionmaker(
        postgres_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    fake_clients: list[EndToEndFakeGitHubClient] = []
    providers: list[MockAIReviewProvider] = []
    processors: list[WebhookReviewProcessor] = []

    def fake_database_engine(database_url):
        return postgres_engine

    def fake_session_factory(engine):
        return session_factory

    def fake_github_client_factory(
        token: str | None = None,
    ) -> EndToEndFakeGitHubClient:
        client = EndToEndFakeGitHubClient(
            owner=owner,
            repo=repo,
            pull_number=pull_number,
            repository_id=repository_id,
            head_sha=head_sha,
            base_sha=base_sha,
            tree_sha=tree_sha,
            file_sha=file_sha,
            source=source,
        )
        fake_clients.append(client)
        return client

    original_provider_factory = main.create_ai_review_provider_selection

    def mock_provider_factory(
        settings: Settings,
    ) -> AIReviewProviderSelection | None:
        selection = original_provider_factory(
            settings,
            mock_result=mock_result,
            mock_profile_identity="m15-real-worker-e2e-v1",
        )
        assert selection is not None
        assert isinstance(selection.provider, MockAIReviewProvider)
        providers.append(selection.provider)
        return selection

    original_processor_class = main.WebhookReviewProcessor

    def real_processor_factory(
        *,
        workflow_service: ReviewWorkflowService,
        recovery_service: PersistedReviewRecoveryService,
        github_client: EndToEndFakeGitHubClient,
        publishing_enabled: bool,
    ) -> WebhookReviewProcessor:
        processor = original_processor_class(
            workflow_service=workflow_service,
            recovery_service=recovery_service,
            github_client=github_client,
            publishing_enabled=publishing_enabled,
        )
        processors.append(processor)
        return processor

    monkeypatch.setattr(
        main,
        "create_database_engine",
        fake_database_engine,
    )
    monkeypatch.setattr(
        main,
        "create_session_factory",
        fake_session_factory,
    )
    monkeypatch.setattr(
        main,
        "GitHubClient",
        fake_github_client_factory,
    )
    monkeypatch.setattr(
        main,
        "create_ai_review_provider_selection",
        mock_provider_factory,
    )
    monkeypatch.setattr(
        main,
        "WebhookReviewProcessor",
        real_processor_factory,
    )

    settings = Settings(
        _env_file=None,
        environment="testing",
        ai_provider="mock",
        database_url=SecretStr(
            postgres_engine.url.render_as_string(hide_password=True)
        ),
        webhook_job_queue_backend="postgres",
        webhook_worker_enabled=True,
        webhook_worker_poll_interval_seconds=1,
        webhook_worker_max_attempts=1,
        webhook_worker_retry_delay_seconds=0,
        webhook_database_path=tmp_path / "m15-e2e-webhooks.sqlite3",
        github_webhook_secret=SecretStr(SECRET),
        enable_review_publishing=False,
    )

    app = main.create_app(settings=settings)

    payload = {
        "action": "opened",
        "repository": {
            "name": repo,
            "owner": {"login": owner},
        },
        "pull_request": {"number": pull_number},
    }

    body = json.dumps(payload).encode("utf-8")

    digest = hmac.new(
        SECRET.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()

    headers = {
        "X-Hub-Signature-256": f"sha256={digest}",
        "X-GitHub-Event": "pull_request",
        "X-GitHub-Delivery": delivery_id,
    }

    try:
        async with app.router.lifespan_context(app):
            assert isinstance(
                app.state.webhook_job_queue_port,
                PostgresWebhookJobQueueAdapter,
            )
            assert app.state.webhook_job_queue is None
            assert app.state.webhook_worker is not None

            transport = httpx.ASGITransport(app=app)

            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://test",
            ) as client:
                response = await client.post(
                    "/api/v1/webhooks/github",
                    content=body,
                    headers=headers,
                )

            assert response.status_code == 202
            assert response.json()["status"] == "queued"
            assert response.json()["delivery_id"] == delivery_id

            queue = app.state.webhook_job_queue_port
            deadline = asyncio.get_running_loop().time() + 10
            job = await queue.get_job(delivery_id)

            while (
                job is None or job.status not in {"completed", "failed"}
            ) and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.025)
                job = await queue.get_job(delivery_id)

            assert job is not None
            assert job.status == "completed", (
                f"Worker did not complete the job. "
                f"status={job.status}, error={job.last_error}"
            )
            assert job.attempts == 1
            assert job.last_error is None
            assert job.lease_expires_at is None

            assert len(fake_clients) == 1
            assert len(providers) == 1
            assert len(processors) == 1

            async with session_factory() as session:
                delivery = await session.scalar(
                    select(WebhookReviewDelivery).where(
                        WebhookReviewDelivery.delivery_id == delivery_id
                    )
                )

                assert delivery is not None

                analysis = await session.get(
                    Analysis,
                    delivery.analysis_id,
                )

                assert analysis is not None
                assert analysis.status == "succeeded"
                assert analysis.ai_review_summary == mock_result.summary
                assert analysis.prepared_review_comments
                assert len(analysis.prepared_review_comments) >= 1

                assessments = list(
                    (
                        await session.scalars(
                            select(AIReviewAssessment).where(
                                AIReviewAssessment.analysis_id == analysis.id
                            )
                        )
                    ).all()
                )

                assert len(assessments) == 1
                assert assessments[0].title == candidate.title
                assert assessments[0].evidence_match_status == "matched"
                assert assessments[0].evidence_match_reason == "exact_match"

                findings = list(
                    (
                        await session.scalars(
                            select(Finding).where(Finding.analysis_id == analysis.id)
                        )
                    ).all()
                )

                assert len(findings) >= 1

            assert len(providers[0].reviewed_inputs) == 1

            # Exercise actual persisted recovery using the real processor.
            recovered = await processors[0].process(
                owner=owner,
                repo=repo,
                pull_number=pull_number,
                delivery_id=delivery_id,
            )

            assert recovered.status == "dry_run"
            assert recovered.comment_count >= 1

            # Recovery must reuse persisted review data, not execute AI again.
            assert len(providers[0].reviewed_inputs) == 1

            # Dry-run must never read or create a GitHub review.
            assert fake_clients[0].review_lookup_calls == []
            assert fake_clients[0].review_creation_calls == []

            assert fake_clients[0].file_content_calls

    finally:
        # Remove only records created by this unique integration-test PR.
        repository_ids = select(Repository.id).where(
            Repository.github_repository_id == repository_id
        )

        pull_request_ids = select(PullRequest.id).where(
            PullRequest.repository_id.in_(repository_ids),
            PullRequest.number == pull_number,
        )

        analysis_ids = select(Analysis.id).where(
            Analysis.pull_request_id.in_(pull_request_ids)
        )

        async with session_factory.begin() as session:
            await session.execute(
                delete(WebhookReviewDelivery).where(
                    WebhookReviewDelivery.delivery_id == delivery_id
                )
            )
            await session.execute(
                delete(Finding).where(Finding.analysis_id.in_(analysis_ids))
            )
            await session.execute(
                delete(AIReviewAssessment).where(
                    AIReviewAssessment.analysis_id.in_(analysis_ids)
                )
            )
            await session.execute(delete(Analysis).where(Analysis.id.in_(analysis_ids)))
            await session.execute(
                delete(PullRequest).where(PullRequest.id.in_(pull_request_ids))
            )
            await session.execute(
                delete(Repository).where(
                    Repository.github_repository_id == repository_id
                )
            )
            await session.execute(
                delete(WebhookJobRecord).where(
                    WebhookJobRecord.delivery_id == delivery_id
                )
            )

    assert len(fake_clients) == 1
    assert fake_clients[0].closed is True
