from typing import cast
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

import codeguard.services.webhook_review_processor as processor_module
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
from codeguard.analyzers.python_ast import PythonAnalysisResult
from codeguard.github.client import GitHubClient
from codeguard.review.comment_models import InlineReviewComment
from codeguard.review.finding_models import ReviewReport
from codeguard.review.report_builder import build_review_report
from codeguard.review.review_publisher import ReviewPublishResult
from codeguard.services.persisted_review_recovery import (
    PersistedReviewRecoveryService,
    RecoveredReview,
    ReviewAnalysisInProgressError,
)
from codeguard.services.pull_request_analyzer import (
    FileAnalysisResult,
    PullRequestAnalysisResult,
)
from codeguard.services.review_workflow import (
    ReviewWorkflowResult,
    ReviewWorkflowService,
)
from codeguard.services.webhook_review_processor import (
    WebhookReviewProcessor,
)


def make_workflow_result(
    analysis: PullRequestAnalysisResult,
    report: ReviewReport,
) -> ReviewWorkflowResult:
    return ReviewWorkflowResult(
        repository_id=uuid4(),
        pull_request_id=uuid4(),
        analysis_id=uuid4(),
        analysis=analysis,
        report=report,
    )


@pytest.mark.parametrize(
    ("publishing_enabled", "expected_dry_run"),
    [
        (False, True),
        (True, False),
    ],
)
async def test_processor_respects_publishing_setting(
    monkeypatch: pytest.MonkeyPatch,
    publishing_enabled: bool,
    expected_dry_run: bool,
) -> None:
    analysis = cast(PullRequestAnalysisResult, object())
    report = cast(ReviewReport, object())
    workflow_result = make_workflow_result(analysis, report)
    github_client = cast(GitHubClient, object())

    workflow = Mock(spec=ReviewWorkflowService)
    workflow.execute = AsyncMock(return_value=workflow_result)

    expected_result = ReviewPublishResult(
        status="dry_run" if expected_dry_run else "published",
        comment_count=1,
        review_body="Test review",
        comments=(),
    )

    observed: dict[str, object] = {}

    class FakePublisher:
        def __init__(
            self,
            *,
            github_client: GitHubClient,
            dry_run: bool,
        ) -> None:
            observed["github_client"] = github_client
            observed["dry_run"] = dry_run

        async def publish(
            self,
            report: ReviewReport,
            analysis: PullRequestAnalysisResult,
        ) -> ReviewPublishResult:
            observed["report"] = report
            observed["analysis"] = analysis
            return expected_result

    monkeypatch.setattr(
        processor_module,
        "ReviewPublisher",
        FakePublisher,
    )

    processor = WebhookReviewProcessor(
        workflow_service=cast(ReviewWorkflowService, workflow),
        github_client=github_client,
        publishing_enabled=publishing_enabled,
    )

    result = await processor.process(
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
    )

    workflow.execute.assert_awaited_once_with(
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
        trigger_source="webhook",
        delivery_id=None,
    )

    assert observed["github_client"] is github_client
    assert observed["dry_run"] is expected_dry_run
    assert observed["report"] is report
    assert observed["analysis"] is analysis
    assert result is expected_result


async def test_processor_propagates_workflow_failure() -> None:
    workflow = Mock(spec=ReviewWorkflowService)
    workflow.execute = AsyncMock(
        side_effect=RuntimeError("Simulated workflow failure"),
    )

    processor = WebhookReviewProcessor(
        workflow_service=cast(ReviewWorkflowService, workflow),
        github_client=cast(GitHubClient, object()),
        publishing_enabled=False,
    )

    with pytest.raises(
        RuntimeError,
        match="Simulated workflow failure",
    ):
        await processor.process(
            owner="octocat",
            repo="CodeGuard",
            pull_number=42,
        )

    workflow.execute.assert_awaited_once()


async def test_processor_passes_ai_assessment_report_to_publisher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate = AIFindingCandidate(
        title="Potential unsafe value handling",
        severity="medium",
        confidence="medium",
        file_path="src/auth.py",
        line_number=1,
        problem="The returned value may not be validated.",
        evidence="return value",
        why_it_matters="Unexpected values may reach downstream code.",
        suggested_fix="Validate the value before returning it.",
        recommended_validation="Add tests for malformed values.",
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

    ai_review_result = AIReviewExecutionResult(
        provider_result=AIReviewResult(
            summary="One potential issue was assessed.",
            findings=(candidate,),
        ),
        assessments=(assessment,),
    )

    analysis = PullRequestAnalysisResult(
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
        title="Improve authentication",
        state="open",
        head_sha="abc123",
        base_sha="def456",
        html_url="https://github.com/octocat/CodeGuard/pull/42",
        files=(
            FileAnalysisResult(
                file_path="src/auth.py",
                status="modified",
                additions=1,
                deletions=0,
                changes=1,
                previous_filename=None,
                ast_result=PythonAnalysisResult(
                    file_path="src/auth.py",
                    functions=(),
                    classes=(),
                    imports=(),
                    calls=(),
                ),
                risk_findings=(),
                added_line_numbers=frozenset({1}),
                changed_line_findings=(),
                line_mapping_error=None,
            ),
        ),
        ai_review_result=ai_review_result,
    )

    expected_report = build_review_report(analysis)
    workflow_result = make_workflow_result(analysis, expected_report)

    workflow = Mock(spec=ReviewWorkflowService)
    workflow.execute = AsyncMock(return_value=workflow_result)

    github_client = cast(GitHubClient, object())

    expected_result = ReviewPublishResult(
        status="dry_run",
        comment_count=0,
        review_body="Test review",
        comments=(),
    )

    observed: dict[str, object] = {}

    class FakePublisher:
        def __init__(
            self,
            *,
            github_client: GitHubClient,
            dry_run: bool,
        ) -> None:
            observed["github_client"] = github_client
            observed["dry_run"] = dry_run

        async def publish(
            self,
            report: ReviewReport,
            analysis: PullRequestAnalysisResult,
        ) -> ReviewPublishResult:
            observed["report"] = report
            observed["analysis"] = analysis
            return expected_result

    monkeypatch.setattr(
        processor_module,
        "ReviewPublisher",
        FakePublisher,
    )

    processor = WebhookReviewProcessor(
        workflow_service=cast(ReviewWorkflowService, workflow),
        github_client=github_client,
        publishing_enabled=False,
    )

    result = await processor.process(
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
    )

    workflow.execute.assert_awaited_once_with(
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
        trigger_source="webhook",
        delivery_id=None,
    )

    report = observed["report"]
    assert isinstance(report, ReviewReport)
    assert report == expected_report
    assert report.ai_review_summary == "One potential issue was assessed."
    assert report.ai_assessments == (assessment,)
    assert report.findings == ()
    assert report.total_findings == 0

    assert observed["github_client"] is github_client
    assert observed["dry_run"] is True
    assert observed["analysis"] is analysis
    assert result is expected_result


async def test_processor_publishes_recovered_review_without_rerunning_workflow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = cast(ReviewReport, object())
    comment = InlineReviewComment(
        path="src/auth.py",
        line=12,
        body="Previously prepared security comment.",
    )
    comments = (comment,)

    recovered = RecoveredReview(
        analysis_id=uuid4(),
        status="succeeded",
        report=report,
        comments=comments,
    )

    recovery = Mock(spec=PersistedReviewRecoveryService)
    recovery.recover = AsyncMock(return_value=recovered)

    workflow = Mock(spec=ReviewWorkflowService)
    workflow.execute = AsyncMock()

    github_client = cast(GitHubClient, object())

    expected_result = ReviewPublishResult(
        status="dry_run",
        comment_count=1,
        review_body="Recovered review",
        comments=comments,
    )

    publisher = Mock()
    publisher.publish_prepared = AsyncMock(return_value=expected_result)
    publisher.publish = AsyncMock()

    publisher_factory = Mock(return_value=publisher)
    monkeypatch.setattr(
        processor_module,
        "ReviewPublisher",
        publisher_factory,
    )

    processor = WebhookReviewProcessor(
        workflow_service=cast(ReviewWorkflowService, workflow),
        github_client=github_client,
        publishing_enabled=False,
        recovery_service=cast(PersistedReviewRecoveryService, recovery),
    )

    result = await processor.process(
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
        delivery_id="delivery-recovered-001",
    )

    recovery.recover.assert_awaited_once_with(
        delivery_id="delivery-recovered-001",
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
    )
    workflow.execute.assert_not_awaited()

    publisher.publish_prepared.assert_awaited_once_with(
        report=report,
        comments=comments,
    )
    publisher.publish.assert_not_awaited()

    assert result is expected_result


async def test_processor_runs_workflow_when_recovery_returns_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    analysis = cast(PullRequestAnalysisResult, object())
    report = cast(ReviewReport, object())
    workflow_result = make_workflow_result(analysis, report)

    recovery = Mock(spec=PersistedReviewRecoveryService)
    recovery.recover = AsyncMock(return_value=None)

    workflow = Mock(spec=ReviewWorkflowService)
    workflow.execute = AsyncMock(return_value=workflow_result)

    github_client = cast(GitHubClient, object())

    expected_result = ReviewPublishResult(
        status="dry_run",
        comment_count=0,
        review_body="New review",
        comments=(),
    )

    publisher = Mock()
    publisher.publish = AsyncMock(return_value=expected_result)
    publisher.publish_prepared = AsyncMock()

    monkeypatch.setattr(
        processor_module,
        "ReviewPublisher",
        Mock(return_value=publisher),
    )

    processor = WebhookReviewProcessor(
        workflow_service=cast(ReviewWorkflowService, workflow),
        github_client=github_client,
        publishing_enabled=False,
        recovery_service=cast(PersistedReviewRecoveryService, recovery),
    )

    result = await processor.process(
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
        delivery_id="delivery-new-001",
    )

    recovery.recover.assert_awaited_once()
    workflow.execute.assert_awaited_once_with(
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
        trigger_source="webhook",
        delivery_id="delivery-new-001",
    )

    publisher.publish.assert_awaited_once_with(
        report=report,
        analysis=analysis,
    )
    publisher.publish_prepared.assert_not_awaited()

    assert result is expected_result


async def test_processor_does_not_start_workflow_when_analysis_is_in_progress() -> None:
    recovery = Mock(spec=PersistedReviewRecoveryService)
    recovery.recover = AsyncMock(
        side_effect=ReviewAnalysisInProgressError("Analysis is still running."),
    )

    workflow = Mock(spec=ReviewWorkflowService)
    workflow.execute = AsyncMock()

    processor = WebhookReviewProcessor(
        workflow_service=cast(ReviewWorkflowService, workflow),
        github_client=cast(GitHubClient, object()),
        publishing_enabled=False,
        recovery_service=cast(PersistedReviewRecoveryService, recovery),
    )

    with pytest.raises(
        ReviewAnalysisInProgressError,
        match="Analysis is still running",
    ):
        await processor.process(
            owner="octocat",
            repo="CodeGuard",
            pull_number=42,
            delivery_id="delivery-active-001",
        )

    recovery.recover.assert_awaited_once()
    workflow.execute.assert_not_awaited()


async def test_processor_fails_safely_when_recovery_is_not_configured() -> None:
    workflow = Mock(spec=ReviewWorkflowService)
    workflow.execute = AsyncMock()

    processor = WebhookReviewProcessor(
        workflow_service=cast(ReviewWorkflowService, workflow),
        github_client=cast(GitHubClient, object()),
        publishing_enabled=False,
    )

    with pytest.raises(
        RuntimeError,
        match="Persisted review recovery is not configured",
    ):
        await processor.process(
            owner="octocat",
            repo="CodeGuard",
            pull_number=42,
            delivery_id="delivery-unconfigured-001",
        )

    workflow.execute.assert_not_awaited()
