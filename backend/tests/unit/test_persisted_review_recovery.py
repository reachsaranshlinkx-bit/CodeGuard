from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import codeguard.services.persisted_review_recovery as recovery_module
from codeguard.services.persisted_review_recovery import (
    PersistedReviewRecoveryService,
    ReviewAnalysisInProgressError,
)


class AsyncContextManager:
    """Provide a minimal asynchronous context manager for session tests."""

    def __init__(self, value: object | None = None) -> None:
        self.value = value

    async def __aenter__(self) -> object | None:
        return self.value

    async def __aexit__(
        self,
        exc_type: object,
        exc: object,
        traceback: object,
    ) -> bool:
        return False


def make_recovery_harness(
    monkeypatch: pytest.MonkeyPatch,
    *,
    status: str = "succeeded",
    association_exists: bool = True,
    analysis_exists: bool = True,
    pull_request_exists: bool = True,
    owner: str = "octocat",
    repo: str = "CodeGuard",
    pull_number: int = 42,
    findings_pages: list[list[object]] | None = None,
    assessment_pages: list[list[object]] | None = None,
) -> SimpleNamespace:
    """Build a recovery service with isolated repository dependencies."""

    analysis_id = uuid4()
    pull_request_id = uuid4()

    association = (
        SimpleNamespace(analysis_id=analysis_id) if association_exists else None
    )

    analysis = (
        SimpleNamespace(
            id=analysis_id,
            pull_request_id=pull_request_id,
            status=status,
            lease_token=None,
            lease_expires_at=None,
            repository_owner_login=owner,
            repository_name=repo,
            prepared_review_comments=[],
        )
        if analysis_exists
        else None
    )

    pull_request = (
        SimpleNamespace(
            id=pull_request_id,
            number=pull_number,
        )
        if pull_request_exists
        else None
    )

    delivery_repository = SimpleNamespace(
        get_by_delivery_id=AsyncMock(return_value=association)
    )

    analysis_repository = SimpleNamespace(get_by_id=AsyncMock(return_value=analysis))

    pull_request_repository = SimpleNamespace(
        get_by_id=AsyncMock(return_value=pull_request)
    )

    finding_repository = SimpleNamespace(
        get_by_analysis=AsyncMock(
            side_effect=findings_pages if findings_pages is not None else [[]]
        )
    )

    assessment_repository = SimpleNamespace(
        get_by_analysis=AsyncMock(
            side_effect=assessment_pages if assessment_pages is not None else [[]]
        )
    )

    monkeypatch.setattr(
        recovery_module,
        "WebhookReviewDeliveryRepository",
        lambda session: delivery_repository,
    )
    monkeypatch.setattr(
        recovery_module,
        "AnalysisRepository",
        lambda session: analysis_repository,
    )
    monkeypatch.setattr(
        recovery_module,
        "PullRequestRepository",
        lambda session: pull_request_repository,
    )
    monkeypatch.setattr(
        recovery_module,
        "FindingRepository",
        lambda session: finding_repository,
    )
    monkeypatch.setattr(
        recovery_module,
        "AIReviewAssessmentRepository",
        lambda session: assessment_repository,
    )

    report = object()
    comments = ()

    report_mapper = Mock(return_value=report)
    comments_mapper = Mock(return_value=comments)

    monkeypatch.setattr(
        recovery_module,
        "map_persisted_review_report",
        report_mapper,
    )
    monkeypatch.setattr(
        recovery_module,
        "map_persisted_review_comments",
        comments_mapper,
    )

    session = Mock()
    session.begin.return_value = AsyncContextManager()

    session_factory = Mock(return_value=AsyncContextManager(session))

    service = PersistedReviewRecoveryService(
        session_factory=session_factory,
    )

    return SimpleNamespace(
        service=service,
        report=report,
        comments=comments,
        report_mapper=report_mapper,
        comments_mapper=comments_mapper,
        delivery_repository=delivery_repository,
        analysis_repository=analysis_repository,
        finding_repository=finding_repository,
        assessment_repository=assessment_repository,
        analysis_id=analysis_id,
    )


async def test_recovery_returns_none_when_delivery_is_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = make_recovery_harness(
        monkeypatch,
        association_exists=False,
    )

    result = await harness.service.recover(
        delivery_id="unknown-delivery",
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
    )

    assert result is None
    harness.analysis_repository.get_by_id.assert_not_awaited()


@pytest.mark.parametrize("status", ["succeeded", "partial"])
async def test_recovery_reconstructs_completed_review(
    monkeypatch: pytest.MonkeyPatch,
    status: str,
) -> None:
    harness = make_recovery_harness(
        monkeypatch,
        status=status,
    )

    result = await harness.service.recover(
        delivery_id="delivery-001",
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
    )

    assert result is not None
    assert result.analysis_id == harness.analysis_id
    assert result.status == status
    assert result.report is harness.report
    assert result.comments == harness.comments

    harness.report_mapper.assert_called_once()
    harness.comments_mapper.assert_called_once_with([])


@pytest.mark.parametrize(
    "pull_number",
    [0, -1, True, 1.5, "42"],
)
async def test_recovery_rejects_invalid_pull_number(
    pull_number: object,
) -> None:
    """Reject invalid pull request numbers before accessing the database."""

    session_factory = MagicMock()

    service = PersistedReviewRecoveryService(
        session_factory=cast(
            async_sessionmaker[AsyncSession],
            session_factory,
        ),
    )

    with pytest.raises(
        ValueError,
        match="pull_number must be a positive integer",
    ):
        await service.recover(
            delivery_id="recovery-validation-test-001",
            owner="octocat",
            repo="CodeGuard",
            pull_number=cast(int, pull_number),
        )

    session_factory.assert_not_called()


@pytest.mark.parametrize("status", ["queued", "running"])
async def test_recovery_rejects_active_analysis(
    monkeypatch: pytest.MonkeyPatch,
    status: str,
) -> None:
    harness = make_recovery_harness(
        monkeypatch,
        status=status,
    )

    with pytest.raises(ReviewAnalysisInProgressError):
        await harness.service.recover(
            delivery_id="delivery-001",
            owner="octocat",
            repo="CodeGuard",
            pull_number=42,
        )

    harness.report_mapper.assert_not_called()


@pytest.mark.parametrize("status", ["failed", "cancelled"])
async def test_recovery_returns_none_for_terminal_failed_analysis(
    monkeypatch: pytest.MonkeyPatch,
    status: str,
) -> None:
    harness = make_recovery_harness(
        monkeypatch,
        status=status,
    )

    result = await harness.service.recover(
        delivery_id="delivery-001",
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
    )

    assert result is None
    harness.report_mapper.assert_not_called()


@pytest.mark.parametrize(
    ("owner", "repo", "pull_number"),
    [
        ("another-user", "CodeGuard", 42),
        ("octocat", "AnotherRepo", 42),
        ("octocat", "CodeGuard", 99),
    ],
)
async def test_recovery_rejects_mismatched_target(
    monkeypatch: pytest.MonkeyPatch,
    owner: str,
    repo: str,
    pull_number: int,
) -> None:
    harness = make_recovery_harness(monkeypatch)

    with pytest.raises(ValueError, match="target does not match"):
        await harness.service.recover(
            delivery_id="delivery-001",
            owner=owner,
            repo=repo,
            pull_number=pull_number,
        )


@pytest.mark.parametrize(
    ("analysis_exists", "pull_request_exists"),
    [
        (False, True),
        (True, False),
    ],
)
async def test_recovery_rejects_missing_related_records(
    monkeypatch: pytest.MonkeyPatch,
    analysis_exists: bool,
    pull_request_exists: bool,
) -> None:
    harness = make_recovery_harness(
        monkeypatch,
        analysis_exists=analysis_exists,
        pull_request_exists=pull_request_exists,
    )

    with pytest.raises(RuntimeError):
        await harness.service.recover(
            delivery_id="delivery-001",
            owner="octocat",
            repo="CodeGuard",
            pull_number=42,
        )


async def test_recovery_loads_all_pages_of_findings_and_assessments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_findings_page = [object() for _ in range(100)]
    second_findings_page = [object()]

    first_assessments_page = [object() for _ in range(100)]
    second_assessments_page = [object()]

    harness = make_recovery_harness(
        monkeypatch,
        findings_pages=[
            first_findings_page,
            second_findings_page,
        ],
        assessment_pages=[
            first_assessments_page,
            second_assessments_page,
        ],
    )

    result = await harness.service.recover(
        delivery_id="delivery-001",
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
    )

    assert result is not None

    report_arguments = harness.report_mapper.call_args.kwargs

    assert len(report_arguments["findings"]) == 101
    assert len(report_arguments["ai_assessments"]) == 101

    assert harness.finding_repository.get_by_analysis.await_count == 2
    assert harness.assessment_repository.get_by_analysis.await_count == 2


async def test_recovery_rejects_missing_prepared_comments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = make_recovery_harness(monkeypatch)

    harness.comments_mapper.side_effect = ValueError(
        "Prepared review comments are missing."
    )

    with pytest.raises(ValueError, match="Prepared review comments"):
        await harness.service.recover(
            delivery_id="delivery-001",
            owner="octocat",
            repo="CodeGuard",
            pull_number=42,
        )
