import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from codeguard.ai.contracts import AIFindingCandidate, AIReviewResult
from codeguard.ai.engine import (
    AIReviewExecutionResult,
    AIReviewFindingAssessment,
)
from codeguard.ai.evidence_matching import (
    EvidenceMatchReason,
    EvidenceMatchResult,
    EvidenceMatchStatus,
)
from codeguard.ai.execution_coordinator import AIExecutionCoordinator
from codeguard.ai.factory import create_ai_review_provider_selection
from codeguard.ai.mock_provider import MockAIReviewProvider
from codeguard.ai.operation_repository import AIOperationRepository
from codeguard.analyzers.python_ast import PythonAnalysisResult, PythonASTAnalyzer
from codeguard.analyzers.python_risk import RiskFinding
from codeguard.context.file_discovery import DiscoveredPythonFile
from codeguard.context.source_snapshot import (
    RepositoryContextBuildResult,
    RepositorySourceFile,
    RepositorySourceSnapshot,
)
from codeguard.context.symbols import (
    FileSymbolIndex,
    RepositoryFileFailure,
    RepositorySymbolIndex,
)
from codeguard.core.config import Settings
from codeguard.db.models import (
    AIReviewAssessment,
    Analysis,
    Finding,
    PullRequest,
    Repository,
    WebhookReviewDelivery,
)
from codeguard.db.repositories import AnalysisRepository
from codeguard.github.schemas import (
    GitHubPullRequest,
    GitHubPullRequestFile,
    GitHubRepository,
)
from codeguard.review.review_publisher import ReviewPublisher
from codeguard.services.analysis_lease_heartbeat import (
    AnalysisLeaseLostError,
)
from codeguard.services.persisted_review_recovery import (
    PersistedReviewRecoveryService,
    ReviewAnalysisInProgressError,
)
from codeguard.services.pull_request_analyzer import (
    FileAnalysisResult,
    PullRequestAnalysisResult,
    PullRequestAnalyzer,
)
from codeguard.services.review_workflow import ReviewWorkflowService
from codeguard.services.webhook_review_processor import WebhookReviewProcessor
from codeguard.webhooks.schema_migrations import migrate_webhook_database

pytestmark = pytest.mark.postgres

OWNER = "octocat"
REPO = "CodeGuard"
PULL_NUMBER = 42

HEAD_SHA = "a" * 40
BASE_SHA = "b" * 40


@pytest.fixture
async def review_workflow_session_factory(
    postgres_engine: AsyncEngine,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Provide a multi-session factory isolated by an outer transaction."""

    async with postgres_engine.connect() as connection:
        outer_transaction = await connection.begin()

        factory = async_sessionmaker(
            bind=connection,
            class_=AsyncSession,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )

        try:
            yield factory
        finally:
            if outer_transaction.is_active:
                await outer_transaction.rollback()


class FakeGitHubMetadataClient:
    """Provide repository and pull request metadata without network calls."""

    def __init__(self) -> None:
        self.repository = GitHubRepository(
            id=987654321,
            name=REPO,
            full_name=f"{OWNER}/{REPO}",
            private=False,
            html_url=f"https://github.com/{OWNER}/{REPO}",
            description="CodeGuard integration test repository",
            default_branch="main",
            owner={"login": OWNER, "id": 123456},
            language="Python",
            created_at=datetime(2025, 1, 1, tzinfo=UTC),
            updated_at=datetime(2025, 1, 2, tzinfo=UTC),
        )

        self.pull_request = GitHubPullRequest(
            url=f"https://api.github.com/repos/{OWNER}/{REPO}/pulls/{PULL_NUMBER}",
            html_url=f"https://github.com/{OWNER}/{REPO}/pull/{PULL_NUMBER}",
            number=PULL_NUMBER,
            state="open",
            title="Improve authentication",
            body="Integration test pull request.",
            draft=False,
            merged=False,
            base={"ref": "main", "sha": BASE_SHA},
            head={"ref": "feature/auth", "sha": HEAD_SHA},
            created_at=datetime(2025, 1, 3, tzinfo=UTC),
            updated_at=datetime(2025, 1, 4, tzinfo=UTC),
        )
        self.review_lookup_calls: list[tuple[str, str, int]] = []
        self.created_reviews: list[dict[str, object]] = []

    async def get_repository(
        self,
        owner: str,
        repo: str,
    ) -> GitHubRepository:
        assert owner == OWNER
        assert repo == REPO
        return self.repository

    async def get_pull_request(
        self,
        owner: str,
        repo: str,
        pull_number: int,
    ) -> GitHubPullRequest:
        assert owner == OWNER
        assert repo == REPO
        assert pull_number == PULL_NUMBER
        return self.pull_request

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
        self.created_reviews.append(
            {
                "owner": owner,
                "repo": repo,
                "pull_number": pull_number,
                "commit_id": commit_id,
                "body": body,
                "comments": comments,
            }
        )

        return {"id": 123, "state": "COMMENTED"}


class FakePullRequestAnalyzer:
    """Return a prepared analysis or simulate an analyzer failure."""

    def __init__(
        self,
        analysis: PullRequestAnalysisResult | None = None,
        *,
        error: BaseException | None = None,
    ) -> None:
        self.analysis = analysis
        self.error = error
        self.calls: list[tuple[str, str, int, GitHubPullRequest | None]] = []

    async def analyze(
        self,
        owner: str,
        repo: str,
        pull_number: int,
        *,
        pull_request: GitHubPullRequest | None = None,
    ) -> PullRequestAnalysisResult:
        self.calls.append((owner, repo, pull_number, pull_request))

        if self.error is not None:
            raise self.error

        if self.analysis is None:
            raise AssertionError("Fake analyzer requires an analysis result.")

        return self.analysis


def make_analysis() -> PullRequestAnalysisResult:
    """Create a realistic static analysis result containing one finding."""

    finding = RiskFinding(
        rule_id="PY001",
        severity="high",
        message="eval() executes dynamically supplied code.",
        file_path="src/auth.py",
        lineno=2,
        cwe="CWE-95",
    )

    ast_result = PythonAnalysisResult(
        file_path="src/auth.py",
        functions=(),
        classes=(),
        imports=(),
        calls=(),
    )

    file_result = FileAnalysisResult(
        file_path="src/auth.py",
        status="modified",
        additions=1,
        deletions=0,
        changes=1,
        previous_filename=None,
        ast_result=ast_result,
        risk_findings=(finding,),
        added_line_numbers=frozenset({2}),
        changed_line_findings=(finding,),
        line_mapping_error=None,
    )

    return PullRequestAnalysisResult(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        title="Improve authentication",
        state="open",
        head_sha=HEAD_SHA,
        base_sha=BASE_SHA,
        html_url=(f"https://github.com/{OWNER}/{REPO}/pull/{PULL_NUMBER}"),
        files=(file_result,),
    )


async def test_persisted_review_recovery_reconstructs_completed_workflow(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Recover the complete historical review from PostgreSQL."""

    delivery_id = "codeguard-recovery-integration-001"

    github = FakeGitHubMetadataClient()
    fake_analyzer = FakePullRequestAnalyzer(make_analysis())

    workflow_service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    # First execute and persist the original review.
    workflow_result = await workflow_service.execute(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        delivery_id=delivery_id,
        trigger_source="webhook",
    )

    assert workflow_result.analysis_id is not None
    assert len(fake_analyzer.calls) == 1

    # Now reconstruct the review from PostgreSQL.
    recovery_service = PersistedReviewRecoveryService(
        session_factory=review_workflow_session_factory,
    )

    recovered = await recovery_service.recover(
        delivery_id=delivery_id,
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
    )

    assert recovered is not None
    assert recovered.analysis_id == workflow_result.analysis_id
    assert recovered.status == "succeeded"

    # Verify historical report reconstruction.
    assert recovered.report.owner == OWNER
    assert recovered.report.repo == REPO
    assert recovered.report.pull_number == PULL_NUMBER
    assert recovered.report.head_sha == HEAD_SHA

    assert recovered.report.findings == workflow_result.report.findings
    assert recovered.report.total_findings == workflow_result.report.total_findings

    # Verify prepared GitHub comments were reconstructed.
    assert len(recovered.comments) == 1

    recovered_comment = recovered.comments[0]

    assert recovered_comment.path == "src/auth.py"
    assert recovered_comment.line == 2
    assert "eval()" in recovered_comment.body

    # Recovery must not execute the AI analyzer again.
    assert len(fake_analyzer.calls) == 1


async def test_processor_publishes_completed_review_recovered_from_postgres(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Publish a recovered review without creating another analysis."""

    delivery_id = "codeguard-processor-recovery-integration-001"

    github = FakeGitHubMetadataClient()
    fake_analyzer = FakePullRequestAnalyzer(make_analysis())

    workflow_service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    # First execution: analyze and persist the completed review.
    original_result = await workflow_service.execute(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        delivery_id=delivery_id,
        trigger_source="webhook",
    )

    assert original_result.analysis_id is not None
    assert len(fake_analyzer.calls) == 1

    # Use the real PostgreSQL recovery service.
    recovery_service = PersistedReviewRecoveryService(
        session_factory=review_workflow_session_factory,
    )

    # Process the same delivery again.
    processor = WebhookReviewProcessor(
        workflow_service=workflow_service,
        github_client=github,
        publishing_enabled=True,
        recovery_service=recovery_service,
    )

    publish_result = await processor.process(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        delivery_id=delivery_id,
    )

    # The recovered comments must be published.
    assert publish_result.status == "published"
    assert publish_result.comment_count == 1
    assert len(publish_result.comments) == 1

    recovered_comment = publish_result.comments[0]
    assert recovered_comment.path == "src/auth.py"
    assert recovered_comment.line == 2
    assert "eval()" in recovered_comment.body

    # GitHub must be checked before publishing.
    assert github.review_lookup_calls == [(OWNER, REPO, PULL_NUMBER)]

    # Exactly one review must have been created.
    assert len(github.created_reviews) == 1

    published_review = github.created_reviews[0]

    assert published_review["owner"] == OWNER
    assert published_review["repo"] == REPO
    assert published_review["pull_number"] == PULL_NUMBER
    assert published_review["commit_id"] == HEAD_SHA

    published_comments = published_review["comments"]

    assert isinstance(published_comments, list)
    assert len(published_comments) == 1
    assert published_comments[0]["path"] == "src/auth.py"
    assert published_comments[0]["line"] == 2
    assert published_comments[0]["side"] == "RIGHT"

    # The analyzer must not execute again.
    assert len(fake_analyzer.calls) == 1

    # No second Analysis record may be created.
    async with review_workflow_session_factory() as session:
        analyses = list((await session.scalars(select(Analysis))).all())

        assert len(analyses) == 1
        assert analyses[0].id == original_result.analysis_id
        assert analyses[0].status == "succeeded"


async def test_recovery_rejects_running_analysis_with_incomplete_lease_metadata(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Fail closed when a running analysis has incomplete lease metadata."""

    delivery_id = "codeguard-incomplete-lease-recovery-001"

    github = FakeGitHubMetadataClient()
    fake_analyzer = FakePullRequestAnalyzer(make_analysis())

    workflow_service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    original_result = await workflow_service.execute(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        delivery_id=delivery_id,
        trigger_source="webhook",
    )

    assert original_result.analysis_id is not None

    # Simulate a running analysis with missing lease information.
    async with review_workflow_session_factory() as session:
        analysis = await session.get(Analysis, original_result.analysis_id)

        assert analysis is not None

        analysis.status = "running"
        analysis.completed_at = None
        analysis.lease_token = None
        analysis.lease_expires_at = None

        await session.commit()

    recovery_service = PersistedReviewRecoveryService(
        session_factory=review_workflow_session_factory,
    )

    with pytest.raises(
        ReviewAnalysisInProgressError,
        match="incomplete lease metadata",
    ):
        await recovery_service.recover(
            delivery_id=delivery_id,
            owner=OWNER,
            repo=REPO,
            pull_number=PULL_NUMBER,
        )

    # Recovery must not start a second analysis or modify the record.
    assert len(fake_analyzer.calls) == 1

    async with review_workflow_session_factory() as session:
        analysis = await session.get(Analysis, original_result.analysis_id)

        assert analysis is not None
        assert analysis.status == "running"
        assert analysis.lease_token is None
        assert analysis.lease_expires_at is None


async def test_processor_rejects_duplicate_for_active_lease(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Do not start a duplicate review while the existing lease is active."""

    delivery_id = "codeguard-active-lease-recovery-001"

    github = FakeGitHubMetadataClient()
    fake_analyzer = FakePullRequestAnalyzer(make_analysis())

    workflow_service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    original_result = await workflow_service.execute(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        delivery_id=delivery_id,
        trigger_source="webhook",
    )

    assert original_result.analysis_id is not None

    # Simulate a worker that is still running and owns an active lease.
    async with review_workflow_session_factory() as session:
        analysis = await session.get(Analysis, original_result.analysis_id)

        assert analysis is not None

        analysis.status = "running"
        analysis.completed_at = None
        analysis.lease_token = uuid4()
        analysis.lease_expires_at = datetime.now(UTC) + timedelta(minutes=5)

        await session.commit()

    recovery_service = PersistedReviewRecoveryService(
        session_factory=review_workflow_session_factory,
    )

    processor = WebhookReviewProcessor(
        workflow_service=workflow_service,
        github_client=github,
        publishing_enabled=True,
        recovery_service=recovery_service,
    )

    with pytest.raises(
        ReviewAnalysisInProgressError,
        match="still has an active lease",
    ):
        await processor.process(
            owner=OWNER,
            repo=REPO,
            pull_number=PULL_NUMBER,
            delivery_id=delivery_id,
        )

    # No second analysis should have been started.
    assert len(fake_analyzer.calls) == 1

    async with review_workflow_session_factory() as session:
        analyses = list((await session.scalars(select(Analysis))).all())

        assert len(analyses) == 1

        analysis = await session.get(Analysis, original_result.analysis_id)

        assert analysis is not None
        assert analysis.status == "running"
        assert analysis.lease_token is not None
        assert analysis.lease_expires_at is not None


async def test_workflow_persists_webhook_delivery_association(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Associate a GitHub delivery ID with its created analysis."""

    delivery_id = "codeguard-workflow-delivery-001"

    github = FakeGitHubMetadataClient()
    fake_analyzer = FakePullRequestAnalyzer(make_analysis())

    service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    result = await service.execute(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        delivery_id=delivery_id,
        trigger_source="webhook",
    )

    async with review_workflow_session_factory() as session:
        association = await session.scalar(
            select(WebhookReviewDelivery).where(
                WebhookReviewDelivery.delivery_id == delivery_id
            )
        )

        assert association is not None
        assert association.delivery_id == delivery_id
        assert association.analysis_id == result.analysis_id

        analysis_record = await session.get(Analysis, result.analysis_id)

        assert analysis_record is not None
        assert analysis_record.status == "succeeded"

        assert analysis_record.trigger_source == "webhook"
        assert analysis_record.requester_github_user_id is None
        assert analysis_record.requester_github_login is None


async def test_invalid_delivery_id_rolls_back_workflow_creation(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Roll back initial workflow records when delivery ID validation fails."""

    github = FakeGitHubMetadataClient()
    fake_analyzer = FakePullRequestAnalyzer(make_analysis())

    service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    with pytest.raises(
        ValueError,
        match="delivery_id must not exceed 255 characters",
    ):
        await service.execute(
            owner=OWNER,
            repo=REPO,
            pull_number=PULL_NUMBER,
            delivery_id="x" * 256,
            trigger_source="webhook",
        )

    # The analyzer must not execute because the initial transaction failed.
    assert fake_analyzer.calls == []

    async with review_workflow_session_factory() as session:
        analyses = list((await session.scalars(select(Analysis))).all())

        deliveries = list((await session.scalars(select(WebhookReviewDelivery))).all())

        repositories = list((await session.scalars(select(Repository))).all())

        pull_requests = list((await session.scalars(select(PullRequest))).all())

        assert analyses == []
        assert deliveries == []
        assert repositories == []
        assert pull_requests == []


async def test_persisted_recovery_fails_expired_lease(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Mark an abandoned running analysis as failed during recovery."""

    delivery_id = "codeguard-expired-lease-recovery-001"

    github = FakeGitHubMetadataClient()
    fake_analyzer = FakePullRequestAnalyzer(make_analysis())

    workflow_service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    original_result = await workflow_service.execute(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        delivery_id=delivery_id,
        trigger_source="webhook",
    )

    assert original_result.analysis_id is not None

    # Simulate a worker crash by making its lease expired.
    async with review_workflow_session_factory() as session:
        analysis = await session.get(Analysis, original_result.analysis_id)

        assert analysis is not None

        analysis.status = "running"
        analysis.completed_at = None
        analysis.lease_token = uuid4()
        analysis.lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)

        await session.commit()

    recovery_service = PersistedReviewRecoveryService(
        session_factory=review_workflow_session_factory,
    )

    recovered = await recovery_service.recover(
        delivery_id=delivery_id,
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
    )

    # Expired analysis is not recoverable as a completed review.
    assert recovered is None

    # Verify the failed state was persisted in PostgreSQL.
    async with review_workflow_session_factory() as session:
        analysis = await session.get(Analysis, original_result.analysis_id)

        assert analysis is not None
        assert analysis.status == "failed"
        assert analysis.started_at is not None
        assert analysis.completed_at is not None
        assert analysis.completed_at >= analysis.started_at
        assert analysis.lease_token is None
        assert analysis.lease_expires_at is None

    assert len(fake_analyzer.calls) == 1


async def test_successful_workflow_persists_database_records(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Persist repository, PR, analysis and findings successfully."""

    github = FakeGitHubMetadataClient()
    fake_analyzer = FakePullRequestAnalyzer(make_analysis())

    service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    result = await service.execute(
        trigger_source="system",
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
    )

    assert result.repository_id is not None
    assert result.pull_request_id is not None
    assert result.analysis_id is not None

    assert len(fake_analyzer.calls) == 1

    owner, repo, pull_number, preloaded_pr = fake_analyzer.calls[0]

    assert owner == OWNER
    assert repo == REPO
    assert pull_number == PULL_NUMBER
    assert preloaded_pr is github.pull_request

    async with review_workflow_session_factory() as session:
        repository = await session.get(Repository, result.repository_id)
        pull_request = await session.get(PullRequest, result.pull_request_id)
        analysis_record = await session.get(Analysis, result.analysis_id)

        assert repository is not None
        assert repository.github_repository_id == github.repository.id
        assert repository.owner_login == OWNER
        assert repository.name == REPO

        assert pull_request is not None
        assert pull_request.repository_id == repository.id
        assert pull_request.number == PULL_NUMBER
        assert pull_request.head_sha == HEAD_SHA

        assert analysis_record is not None
        assert analysis_record.pull_request_id == pull_request.id
        assert analysis_record.status == "succeeded"
        assert analysis_record.trigger_source == "system"
        assert analysis_record.requester_github_user_id is None
        assert analysis_record.requester_github_login is None
        assert analysis_record.started_at is not None
        assert analysis_record.completed_at is not None
        assert analysis_record.files_analyzed == 1
        assert analysis_record.prepared_review_comments is not None

        assert len(analysis_record.prepared_review_comments) == 1

        saved_comment = analysis_record.prepared_review_comments[0]

        assert saved_comment["path"] == "src/auth.py"
        assert saved_comment["line"] == 2
        assert saved_comment["side"] == "RIGHT"
        assert "eval()" in saved_comment["body"]

        finding_records = list(
            (
                await session.scalars(
                    select(Finding).where(Finding.analysis_id == result.analysis_id)
                )
            ).all()
        )

        assert len(finding_records) == result.report.total_findings
        assert len(finding_records) >= 1
        assert all(item.analysis_id == result.analysis_id for item in finding_records)


async def test_manual_workflow_persists_requester_identity(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Persist the authenticated GitHub identity for a manual review."""

    github = FakeGitHubMetadataClient()
    fake_analyzer = FakePullRequestAnalyzer(make_analysis())

    service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    result = await service.execute(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        trigger_source="manual",
        requester_github_user_id="123456789",
        requester_github_login="example-user",
    )

    async with review_workflow_session_factory() as session:
        analysis_record = await session.get(Analysis, result.analysis_id)

        assert analysis_record is not None
        assert analysis_record.status == "succeeded"
        assert analysis_record.trigger_source == "manual"
        assert analysis_record.requester_github_user_id == "123456789"
        assert analysis_record.requester_github_login == "example-user"


async def test_existing_repository_and_pull_request_are_updated(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Update existing GitHub metadata without duplicating database records."""

    github = FakeGitHubMetadataClient()
    fake_analyzer = FakePullRequestAnalyzer(make_analysis())

    service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    # First review creates the repository and pull request.
    first_result = await service.execute(
        trigger_source="system",
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
    )

    # Simulate updated GitHub metadata before the second review.
    github.repository.description = "Updated CodeGuard repository"
    github.repository.default_branch = "develop"

    github.pull_request.title = "Updated authentication"
    github.pull_request.body = "Updated pull request description."

    # Second review should update the existing records.
    second_result = await service.execute(
        trigger_source="system",
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
    )

    # Repository and PR identities must remain unchanged.
    assert second_result.repository_id == first_result.repository_id
    assert second_result.pull_request_id == first_result.pull_request_id

    # Each review must have its own historical analysis.
    assert second_result.analysis_id != first_result.analysis_id

    async with review_workflow_session_factory() as session:
        repositories = list((await session.scalars(select(Repository))).all())

        pull_requests = list((await session.scalars(select(PullRequest))).all())

        analyses = list((await session.scalars(select(Analysis))).all())

        assert len(repositories) == 1
        assert len(pull_requests) == 1
        assert len(analyses) == 2

        repository = repositories[0]
        pull_request = pull_requests[0]

        assert repository.description == "Updated CodeGuard repository"
        assert repository.default_branch == "develop"

        assert pull_request.title == "Updated authentication"
        assert pull_request.body == "Updated pull request description."

        assert all(analysis.status == "succeeded" for analysis in analyses)


async def test_incomplete_repository_context_marks_analysis_partial(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Persist incomplete repository context with partial analysis status."""

    github = FakeGitHubMetadataClient()

    incomplete_context = RepositorySymbolIndex(
        commit_sha=HEAD_SHA,
        files=(),
        failures=(
            RepositoryFileFailure(
                file_path="src/unavailable.py",
                stage="retrieval",
                error_type="TimeoutError",
                message="Synthetic retrieval failure for testing.",
            ),
        ),
    )

    analysis = replace(
        make_analysis(),
        repository_context=incomplete_context,
    )

    fake_analyzer = FakePullRequestAnalyzer(analysis)

    service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    result = await service.execute(
        trigger_source="system",
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
    )

    async with review_workflow_session_factory() as session:
        analysis_record = await session.get(Analysis, result.analysis_id)

        assert analysis_record is not None
        assert analysis_record.status == "partial"

        assert analysis_record.repository_context is not None
        assert analysis_record.repository_context["commit_sha"] == HEAD_SHA
        assert analysis_record.repository_context["is_complete"] is False
        assert analysis_record.repository_context["indexed_file_count"] == 0

        failures = analysis_record.repository_context["failures"]

        assert len(failures) == 1
        assert failures[0]["file_path"] == "src/unavailable.py"
        assert failures[0]["stage"] == "retrieval"
        assert failures[0]["error_type"] == "TimeoutError"

        # Raw failure messages must not be persisted.
        assert "message" not in failures[0]


async def test_workflow_persists_ai_review_assessments(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Persist AI assessments and their evidence matching results."""

    github = FakeGitHubMetadataClient()

    candidate = AIFindingCandidate(
        title="Potential unsafe dynamic execution",
        severity="high",
        confidence="medium",
        file_path="src/auth.py",
        line_number=2,
        problem="The code executes dynamically supplied input.",
        evidence="eval(value)",
        why_it_matters="Untrusted input could execute arbitrary code.",
        suggested_fix="Use a safe parser for the expected input format.",
        recommended_validation="Add a test for untrusted input.",
    )

    assessment = AIReviewFindingAssessment(
        candidate=candidate,
        evidence_match=EvidenceMatchResult(
            status=EvidenceMatchStatus.MATCHED,
            reason=EvidenceMatchReason.EXACT_MATCH,
            file_path=candidate.file_path,
            line_number=candidate.line_number,
        ),
    )

    ai_result = AIReviewExecutionResult(
        provider_result=AIReviewResult(
            summary="One potential security issue was assessed.",
            findings=(candidate,),
        ),
        assessments=(assessment,),
    )

    analysis = replace(
        make_analysis(),
        ai_review_result=ai_result,
    )

    fake_analyzer = FakePullRequestAnalyzer(analysis)

    service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    result = await service.execute(
        trigger_source="system",
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
    )

    async with review_workflow_session_factory() as session:
        analysis_record = await session.get(Analysis, result.analysis_id)

        assert analysis_record is not None
        assert analysis_record.status == "succeeded"
        assert (
            analysis_record.ai_review_summary
            == "One potential security issue was assessed."
        )

        records = list(
            (
                await session.scalars(
                    select(AIReviewAssessment).where(
                        AIReviewAssessment.analysis_id == result.analysis_id
                    )
                )
            ).all()
        )

        assert len(records) == 1

        saved_assessment = records[0]

        assert saved_assessment.title == candidate.title
        assert saved_assessment.severity == candidate.severity
        assert saved_assessment.confidence == candidate.confidence
        assert saved_assessment.file_path == candidate.file_path
        assert saved_assessment.line_number == candidate.line_number
        assert saved_assessment.problem == candidate.problem
        assert saved_assessment.evidence == candidate.evidence
        assert (
            saved_assessment.evidence_match_status == EvidenceMatchStatus.MATCHED.value
        )
        assert (
            saved_assessment.evidence_match_reason
            == EvidenceMatchReason.EXACT_MATCH.value
        )


async def test_analyzer_failure_marks_analysis_failed(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Persist failed status when the analyzer raises an exception."""

    github = FakeGitHubMetadataClient()

    fake_analyzer = FakePullRequestAnalyzer(
        error=RuntimeError("Synthetic analyzer failure"),
    )

    service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    with pytest.raises(RuntimeError, match="Synthetic analyzer failure"):
        await service.execute(
            trigger_source="system",
            owner=OWNER,
            repo=REPO,
            pull_number=PULL_NUMBER,
        )

    async with review_workflow_session_factory() as session:
        analyses = list((await session.scalars(select(Analysis))).all())

        assert len(analyses) == 1

        analysis_record = analyses[0]

        assert analysis_record.status == "failed"
        assert analysis_record.started_at is not None
        assert analysis_record.completed_at is not None


async def test_workflow_renews_lease_while_analyzer_is_running(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Renew the real PostgreSQL lease during long-running analysis."""

    renewal_observed = asyncio.Event()
    renewed_expiries: list[datetime] = []

    original_renew_lease = AnalysisRepository.renew_lease

    async def tracked_renew_lease(
        repository: AnalysisRepository,
        analysis_id: UUID,
        *,
        lease_token: UUID,
        lease_seconds: int,
    ) -> Analysis | None:
        renewed = await original_renew_lease(
            repository,
            analysis_id,
            lease_token=lease_token,
            lease_seconds=lease_seconds,
        )

        if renewed is not None:
            assert renewed.lease_expires_at is not None
            renewed_expiries.append(renewed.lease_expires_at)
            renewal_observed.set()

        return renewed

    monkeypatch.setattr(
        AnalysisRepository,
        "renew_lease",
        tracked_renew_lease,
    )

    class RenewalWaitingAnalyzer:
        async def analyze(
            self,
            owner: str,
            repo: str,
            pull_number: int,
            *,
            pull_request: GitHubPullRequest | None = None,
        ) -> PullRequestAnalysisResult:
            assert owner == OWNER
            assert repo == REPO
            assert pull_number == PULL_NUMBER
            assert pull_request is not None

            # Wait until a real PostgreSQL lease renewal succeeds.
            await asyncio.wait_for(
                renewal_observed.wait(),
                timeout=10,
            )

            # Allow the heartbeat transaction to finish committing.
            await asyncio.sleep(0.05)

            return make_analysis()

    github = FakeGitHubMetadataClient()

    analyzer = RenewalWaitingAnalyzer()

    service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, analyzer),
        lease_seconds=3,
    )

    result = await service.execute(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        trigger_source="system",
    )

    assert len(renewed_expiries) >= 1

    async with review_workflow_session_factory() as session:
        analysis_record = await session.get(
            Analysis,
            result.analysis_id,
        )

        assert analysis_record is not None
        assert analysis_record.status == "succeeded"
        assert analysis_record.lease_token is None
        assert analysis_record.lease_expires_at is None


async def test_workflow_cancels_analyzer_when_lease_ownership_is_lost(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Reject analysis results after another owner replaces the lease."""

    class LeaseReplacingAnalyzer:
        def __init__(self) -> None:
            self.replacement_token = uuid4()
            self.replacement_expiry = datetime.now(UTC) + timedelta(minutes=5)
            self.cancelled = False

        async def analyze(
            self,
            owner: str,
            repo: str,
            pull_number: int,
            *,
            pull_request: GitHubPullRequest | None = None,
        ) -> PullRequestAnalysisResult:
            # Replace the original worker's lease in PostgreSQL.
            # This happens before the next heartbeat renewal.
            async with review_workflow_session_factory() as session:
                running_analyses = list(
                    (
                        await session.scalars(
                            select(Analysis).where(Analysis.status == "running")
                        )
                    ).all()
                )

                assert len(running_analyses) == 1

                analysis_record = running_analyses[0]

                analysis_record.lease_token = self.replacement_token
                analysis_record.lease_expires_at = self.replacement_expiry

                await session.commit()

            # Simulate an analyzer that is still processing.
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                self.cancelled = True
                raise

            raise AssertionError("Analyzer should have been cancelled.")

    github = FakeGitHubMetadataClient()
    analyzer = LeaseReplacingAnalyzer()

    service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, analyzer),
        lease_seconds=3,
    )

    with pytest.raises(AnalysisLeaseLostError):
        await asyncio.wait_for(
            service.execute(
                owner=OWNER,
                repo=REPO,
                pull_number=PULL_NUMBER,
                trigger_source="system",
            ),
            timeout=10,
        )

    assert analyzer.cancelled is True

    async with review_workflow_session_factory() as session:
        analyses = list((await session.scalars(select(Analysis))).all())

        findings = list((await session.scalars(select(Finding))).all())

        assessments = list((await session.scalars(select(AIReviewAssessment))).all())

        assert len(analyses) == 1

        analysis_record = analyses[0]

        # The replacement owner must remain untouched.
        assert analysis_record.status == "running"
        assert analysis_record.lease_token == analyzer.replacement_token
        assert analysis_record.lease_expires_at == analyzer.replacement_expiry

        # The stale analyzer must not persist results.
        assert findings == []
        assert assessments == []


async def test_analyzer_cancellation_marks_analysis_cancelled(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Persist cancelled status when analysis execution is cancelled."""

    github = FakeGitHubMetadataClient()

    fake_analyzer = FakePullRequestAnalyzer(
        error=asyncio.CancelledError(),
    )

    service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    with pytest.raises(asyncio.CancelledError):
        await service.execute(
            owner=OWNER,
            repo=REPO,
            pull_number=PULL_NUMBER,
            trigger_source="system",
        )

    async with review_workflow_session_factory() as session:
        analyses = list((await session.scalars(select(Analysis))).all())

        assert len(analyses) == 1

        analysis_record = analyses[0]

        assert analysis_record.status == "cancelled"
        assert analysis_record.started_at is not None
        assert analysis_record.completed_at is not None


async def test_completion_failure_rolls_back_findings_and_ai_assessments(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rollback findings and AI assessments when completion fails."""

    github = FakeGitHubMetadataClient()

    candidate = AIFindingCandidate(
        title="Potential unsafe dynamic execution",
        severity="high",
        confidence="medium",
        file_path="src/auth.py",
        line_number=2,
        problem="The code executes dynamically supplied input.",
        evidence="eval(value)",
        why_it_matters="Untrusted input could execute arbitrary code.",
        suggested_fix="Use a safe parser for the expected input format.",
        recommended_validation="Add a test for untrusted input.",
    )

    assessment = AIReviewFindingAssessment(
        candidate=candidate,
        evidence_match=EvidenceMatchResult(
            status=EvidenceMatchStatus.MATCHED,
            reason=EvidenceMatchReason.EXACT_MATCH,
            file_path=candidate.file_path,
            line_number=candidate.line_number,
        ),
    )

    ai_result = AIReviewExecutionResult(
        provider_result=AIReviewResult(
            summary="One potential security issue was assessed.",
            findings=(candidate,),
        ),
        assessments=(assessment,),
    )

    analysis = replace(
        make_analysis(),
        ai_review_result=ai_result,
    )

    fake_analyzer = FakePullRequestAnalyzer(analysis)

    # Simulate an analysis record disappearing during completion.
    # The service should detect None and roll back the transaction.
    monkeypatch.setattr(
        AnalysisRepository,
        "complete_owned",
        AsyncMock(return_value=None),
    )

    service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    with pytest.raises(
        RuntimeError,
        match="could not be completed",
    ):
        await service.execute(
            owner=OWNER,
            repo=REPO,
            pull_number=PULL_NUMBER,
            trigger_source="system",
        )

    # Check the final database state after the failed transaction.
    async with review_workflow_session_factory() as session:
        analyses = list((await session.scalars(select(Analysis))).all())

        findings = list((await session.scalars(select(Finding))).all())

        assessments = list((await session.scalars(select(AIReviewAssessment))).all())

        # The original analysis record remains, but it is marked failed.
        assert len(analyses) == 1
        assert analyses[0].status == "failed"
        assert analyses[0].prepared_review_comments is None

        # These records must not survive the failed completion transaction.
        assert findings == []
        assert assessments == []


async def test_processor_retries_expired_analysis_for_same_delivery(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Retry an expired analysis without losing the historical attempt."""

    delivery_id = "codeguard-same-delivery-retry-001"

    github = FakeGitHubMetadataClient()
    fake_analyzer = FakePullRequestAnalyzer(make_analysis())

    workflow_service = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=cast(PullRequestAnalyzer, fake_analyzer),
    )

    # First attempt: create and persist a successful review.
    original_result = await workflow_service.execute(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        delivery_id=delivery_id,
        trigger_source="webhook",
    )

    assert original_result.analysis_id is not None
    assert len(fake_analyzer.calls) == 1

    # Simulate the original worker crashing before its lease expires.
    async with review_workflow_session_factory() as session:
        old_analysis = await session.get(Analysis, original_result.analysis_id)

        assert old_analysis is not None

        old_analysis.status = "running"
        old_analysis.completed_at = None
        old_analysis.lease_token = uuid4()
        old_analysis.lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)

        await session.commit()

    recovery_service = PersistedReviewRecoveryService(
        session_factory=review_workflow_session_factory,
    )

    processor = WebhookReviewProcessor(
        workflow_service=workflow_service,
        github_client=github,
        publishing_enabled=True,
        recovery_service=recovery_service,
    )

    # Process the exact same webhook delivery again.
    publish_result = await processor.process(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        delivery_id=delivery_id,
    )

    assert publish_result.status == "published"

    # First attempt plus one retry.
    assert len(fake_analyzer.calls) == 2

    async with review_workflow_session_factory() as session:
        analyses = list((await session.scalars(select(Analysis))).all())

        assert len(analyses) == 2

        old_analysis = await session.get(
            Analysis,
            original_result.analysis_id,
        )

        assert old_analysis is not None
        assert old_analysis.status == "failed"
        assert old_analysis.lease_token is None
        assert old_analysis.lease_expires_at is None

        association = await session.scalar(
            select(WebhookReviewDelivery).where(
                WebhookReviewDelivery.delivery_id == delivery_id
            )
        )

        assert association is not None
        assert association.analysis_id != original_result.analysis_id

        new_analysis = await session.get(
            Analysis,
            association.analysis_id,
        )

        assert new_analysis is not None
        assert new_analysis.status == "succeeded"
        assert new_analysis.lease_token is None
        assert new_analysis.lease_expires_at is None


async def test_mock_ai_review_flows_through_postgres_workflow_and_dry_run_recovery(
    review_workflow_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """Verify mock AI analysis, PostgreSQL persistence and dry-run recovery."""

    source = "def authenticate(value):\n    return eval(value)\n"

    discovered_file = DiscoveredPythonFile(
        path="src/auth.py",
        sha="c" * 40,
        size_bytes=len(source.encode("utf-8")),
    )

    file_index = FileSymbolIndex(
        discovered_file=discovered_file,
        analysis=PythonASTAnalyzer().analyze(
            source,
            file_path="src/auth.py",
        ),
    )

    context_result = RepositoryContextBuildResult(
        symbol_index=RepositorySymbolIndex(
            commit_sha=HEAD_SHA,
            files=(file_index,),
        ),
        source_snapshot=RepositorySourceSnapshot(
            commit_sha=HEAD_SHA,
            files=(
                RepositorySourceFile(
                    discovered_file=discovered_file,
                    source=source,
                ),
            ),
        ),
    )

    class FakeRepositoryContextBuilder:
        async def build(
            self,
            owner: str,
            repo: str,
            commit_sha: str,
        ) -> RepositorySymbolIndex:
            return context_result.symbol_index

        async def build_with_source(
            self,
            owner: str,
            repo: str,
            commit_sha: str,
        ) -> RepositoryContextBuildResult:
            return context_result

    class FakeGitHubClient(FakeGitHubMetadataClient):
        async def get_all_pull_request_files(
            self,
            owner: str,
            repo: str,
            pull_number: int,
        ) -> list[GitHubPullRequestFile]:
            return [
                GitHubPullRequestFile.model_validate(
                    {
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

        async def get_file_content(
            self,
            owner: str,
            repo: str,
            path: str,
            ref: str,
        ) -> str:
            assert path == "src/auth.py"
            assert ref == HEAD_SHA
            return source

    candidate = AIFindingCandidate(
        title="Potential unsafe dynamic execution",
        severity="high",
        confidence="high",
        file_path="src/auth.py",
        line_number=2,
        problem="The function evaluates its input as code.",
        evidence="    return eval(value)",
        why_it_matters="Untrusted input could execute arbitrary code.",
        suggested_fix="Replace dynamic evaluation with a safe parser.",
        recommended_validation="Add a test for untrusted input.",
    )

    provider_selection = create_ai_review_provider_selection(
        Settings(
            _env_file=None,
            environment="testing",
            ai_provider="mock",
        ),
        mock_result=AIReviewResult(
            summary="One potential security issue was assessed.",
            findings=(candidate,),
        ),
        mock_profile_identity="m14-postgres-review-workflow-v1",
    )

    assert provider_selection is not None
    assert isinstance(provider_selection.provider, MockAIReviewProvider)

    provider = provider_selection.provider

    # Durable AI operations use their existing SQLite repository.
    ai_database_path = tmp_path / "m14-ai-operations.sqlite3"
    migrate_webhook_database(ai_database_path)

    operation_repository = AIOperationRepository(ai_database_path)

    coordinator = AIExecutionCoordinator(
        provider_selection=provider_selection,
        repository=operation_repository,
        lease_duration_seconds=60,
    )

    github = FakeGitHubClient()

    analyzer = PullRequestAnalyzer(
        github_client=github,
        repository_context_builder=FakeRepositoryContextBuilder(),
        ai_execution_coordinator=coordinator,
    )

    workflow = ReviewWorkflowService(
        session_factory=review_workflow_session_factory,
        github_client=github,
        analyzer=analyzer,
    )

    delivery_id = "m14-mock-ai-postgres-workflow-001"

    result = await workflow.execute(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        delivery_id=delivery_id,
        trigger_source="webhook",
    )

    # Verify real mock AI execution.
    assert len(provider.reviewed_inputs) == 1
    assert result.analysis.ai_review_result is not None
    assert (
        result.report.ai_review_summary == "One potential security issue was assessed."
    )
    assert len(result.report.ai_assessments) == 1

    # Verify PostgreSQL persistence.
    async with review_workflow_session_factory() as session:
        analysis_record = await session.get(Analysis, result.analysis_id)

        assert analysis_record is not None
        assert analysis_record.status == "succeeded"
        assert (
            analysis_record.ai_review_summary
            == "One potential security issue was assessed."
        )

        assessments = list(
            (
                await session.scalars(
                    select(AIReviewAssessment).where(
                        AIReviewAssessment.analysis_id == result.analysis_id
                    )
                )
            ).all()
        )

        assert len(assessments) == 1
        assert assessments[0].title == candidate.title
        assert assessments[0].file_path == candidate.file_path
        assert assessments[0].line_number == candidate.line_number
        assert assessments[0].evidence_match_status == EvidenceMatchStatus.MATCHED.value

        findings = list(
            (
                await session.scalars(
                    select(Finding).where(Finding.analysis_id == result.analysis_id)
                )
            ).all()
        )

        assert len(findings) >= 1

    # Verify dry-run publishing does not call GitHub review APIs.
    dry_run = await ReviewPublisher(
        github_client=github,
        dry_run=True,
    ).publish(result.report, result.analysis)

    assert dry_run.status == "dry_run"
    assert dry_run.comment_count >= 1
    assert github.review_lookup_calls == []
    assert github.created_reviews == []

    # Process the same delivery again through real persisted recovery.
    processor = WebhookReviewProcessor(
        workflow_service=workflow,
        github_client=github,
        publishing_enabled=False,
        recovery_service=PersistedReviewRecoveryService(
            session_factory=review_workflow_session_factory,
        ),
    )

    recovered = await processor.process(
        owner=OWNER,
        repo=REPO,
        pull_number=PULL_NUMBER,
        delivery_id=delivery_id,
    )

    assert recovered.status == "dry_run"

    # Recovery must not call the mock provider a second time.
    assert len(provider.reviewed_inputs) == 1

    # Dry-run recovery must not create or look up a GitHub review.
    assert github.review_lookup_calls == []
    assert github.created_reviews == []

    async with review_workflow_session_factory() as session:
        analyses = list((await session.scalars(select(Analysis))).all())
        assert len(analyses) == 1
        assert analyses[0].id == result.analysis_id
        assert analyses[0].status == "succeeded"
