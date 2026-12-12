from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

import codeguard.services.review_history as history_module
from codeguard.services.review_history import ReviewHistoryService

REQUESTER_GITHUB_USER_ID = "123456789"


class AsyncContextManager:
    """Provide a simple async context manager for service tests."""

    def __init__(self, value: object | None = None) -> None:
        self.value = value

    async def __aenter__(self) -> object | None:
        return self.value

    async def __aexit__(self, *args: object) -> None:
        return None


def make_analysis(status: str = "succeeded") -> SimpleNamespace:
    """Create a lightweight persisted analysis record."""

    now = datetime.now(UTC)

    return SimpleNamespace(
        id=uuid4(),
        pull_request_id=uuid4(),
        status=status,
        repository_owner_login="reachsaranshlinkx-bit",
        repository_name="CodeGuard",
        pull_request_title="Python analysis smoke test",
        pull_request_html_url=(
            "https://github.com/reachsaranshlinkx-bit/CodeGuard/pull/79"
        ),
        head_sha="a" * 40,
        files_analyzed=1 if status in {"succeeded", "partial"} else 0,
        files_with_unavailable_mapping=[],
        ai_review_summary=None,
        created_at=now,
        completed_at=now
        if status
        in {
            "succeeded",
            "partial",
            "failed",
            "cancelled",
        }
        else None,
    )


def make_harness(
    monkeypatch: pytest.MonkeyPatch,
    *,
    analysis: SimpleNamespace | None = None,
    pull_request: SimpleNamespace | None = None,
    history_records: list[object] | None = None,
    history_total: int = 0,
    findings_pages: list[list[object]] | None = None,
    assessment_pages: list[list[object]] | None = None,
) -> SimpleNamespace:
    """Build a mocked database/service test harness."""

    session = Mock()
    session.begin.return_value = AsyncContextManager()

    session_factory = Mock(return_value=AsyncContextManager(session))

    analysis_repository = SimpleNamespace(
        list_recent_for_requester=AsyncMock(
            return_value=(history_records or [], history_total)
        ),
        get_by_id_for_requester=AsyncMock(return_value=analysis),
    )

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

    report = object()
    report_mapper = Mock(return_value=report)

    monkeypatch.setattr(
        history_module,
        "AnalysisRepository",
        lambda _session: analysis_repository,
    )
    monkeypatch.setattr(
        history_module,
        "PullRequestRepository",
        lambda _session: pull_request_repository,
    )
    monkeypatch.setattr(
        history_module,
        "FindingRepository",
        lambda _session: finding_repository,
    )
    monkeypatch.setattr(
        history_module,
        "AIReviewAssessmentRepository",
        lambda _session: assessment_repository,
    )
    monkeypatch.setattr(
        history_module,
        "map_persisted_review_report",
        report_mapper,
    )

    service = ReviewHistoryService(
        session_factory=session_factory,
    )

    return SimpleNamespace(
        service=service,
        session_factory=session_factory,
        analysis_repository=analysis_repository,
        pull_request_repository=pull_request_repository,
        finding_repository=finding_repository,
        assessment_repository=assessment_repository,
        report=report,
        report_mapper=report_mapper,
    )


async def test_list_recent_returns_history_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    analysis = make_analysis()

    record = SimpleNamespace(
        analysis=analysis,
        pull_number=79,
        finding_count=1,
    )

    harness = make_harness(
        monkeypatch,
        history_records=[record],
        history_total=2,
    )

    page = await harness.service.list_recent(
        requester_github_user_id=REQUESTER_GITHUB_USER_ID,
        limit=10,
        offset=0,
    )

    assert page.total == 2
    assert page.limit == 10
    assert page.offset == 0
    assert len(page.items) == 1

    item = page.items[0]

    assert item.analysis_id == analysis.id
    assert item.owner == "reachsaranshlinkx-bit"
    assert item.repo == "CodeGuard"
    assert item.pull_number == 79
    assert item.status == "succeeded"
    assert item.files_analyzed == 1
    assert item.total_findings == 1

    harness.analysis_repository.list_recent_for_requester.assert_awaited_once_with(
        requester_github_user_id=REQUESTER_GITHUB_USER_ID,
        status=None,
        limit=10,
        offset=0,
    )


async def test_list_recent_returns_empty_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = make_harness(monkeypatch)

    page = await harness.service.list_recent(
        requester_github_user_id=REQUESTER_GITHUB_USER_ID,
    )

    assert page.items == ()
    assert page.total == 0
    assert page.limit == 20
    assert page.offset == 0


@pytest.mark.parametrize(
    ("limit", "offset", "message"),
    [
        (0, 0, "limit"),
        (101, 0, "limit"),
        (20, -1, "offset"),
        (True, 0, "limit"),
        (20, True, "offset"),
    ],
)
async def test_list_recent_rejects_invalid_pagination(
    limit: int,
    offset: int,
    message: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = make_harness(monkeypatch)

    with pytest.raises(ValueError, match=message):
        await harness.service.list_recent(
            requester_github_user_id=REQUESTER_GITHUB_USER_ID,
            limit=limit,
            offset=offset,
        )

    harness.session_factory.assert_not_called()


async def test_get_detail_returns_none_when_analysis_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = make_harness(monkeypatch)
    analysis_id = uuid4()

    result = await harness.service.get_detail(
        analysis_id,
        requester_github_user_id=REQUESTER_GITHUB_USER_ID,
    )

    assert result is None

    harness.analysis_repository.get_by_id_for_requester.assert_awaited_once_with(
        analysis_id,
        requester_github_user_id=REQUESTER_GITHUB_USER_ID,
    )

    harness.finding_repository.get_by_analysis.assert_not_awaited()
    harness.report_mapper.assert_not_called()


@pytest.mark.parametrize(
    "status",
    ["queued", "running", "failed", "cancelled"],
)
async def test_get_detail_does_not_reconstruct_incomplete_analysis(
    status: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    analysis = make_analysis(status)
    pull_request = SimpleNamespace(
        id=analysis.pull_request_id,
        number=79,
    )

    harness = make_harness(
        monkeypatch,
        analysis=analysis,
        pull_request=pull_request,
    )

    detail = await harness.service.get_detail(
        analysis.id,
        requester_github_user_id=REQUESTER_GITHUB_USER_ID,
    )

    assert detail is not None
    assert detail.item.analysis_id == analysis.id
    assert detail.item.status == status
    assert detail.item.pull_number == 79
    assert detail.report is None

    harness.report_mapper.assert_not_called()


async def test_get_detail_reconstructs_completed_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    analysis = make_analysis("succeeded")

    pull_request = SimpleNamespace(
        id=analysis.pull_request_id,
        number=79,
    )

    finding = SimpleNamespace()
    assessment = SimpleNamespace()

    harness = make_harness(
        monkeypatch,
        analysis=analysis,
        pull_request=pull_request,
        findings_pages=[[finding]],
        assessment_pages=[[assessment]],
    )

    detail = await harness.service.get_detail(
        analysis.id,
        requester_github_user_id=REQUESTER_GITHUB_USER_ID,
    )

    assert detail is not None
    assert detail.item.analysis_id == analysis.id
    assert detail.item.pull_number == 79
    assert detail.item.total_findings == 1
    assert detail.report is harness.report

    harness.report_mapper.assert_called_once_with(
        analysis=analysis,
        pull_request=pull_request,
        findings=[finding],
        ai_assessments=[assessment],
    )


async def test_get_detail_loads_all_pages_of_findings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    analysis = make_analysis("succeeded")
    pull_request = SimpleNamespace(
        id=analysis.pull_request_id,
        number=79,
    )

    first_page = [object() for _ in range(100)]
    second_page = [object()]

    harness = make_harness(
        monkeypatch,
        analysis=analysis,
        pull_request=pull_request,
        findings_pages=[first_page, second_page],
    )

    detail = await harness.service.get_detail(
        analysis.id,
        requester_github_user_id=REQUESTER_GITHUB_USER_ID,
    )

    assert detail is not None
    assert detail.item.total_findings == 101
    assert harness.finding_repository.get_by_analysis.await_count == 2
    assert harness.report_mapper.call_args.kwargs["findings"] == (
        first_page + second_page
    )
