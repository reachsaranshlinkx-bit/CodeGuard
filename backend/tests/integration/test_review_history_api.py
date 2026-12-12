from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from codeguard.api.dependencies import get_review_history_service
from codeguard.api.identity import (
    GitHubPrincipal,
    require_github_identity,
)
from codeguard.core.config import Settings
from codeguard.main import create_app
from codeguard.review.finding_models import ReviewFinding, ReviewReport
from codeguard.services.review_history import (
    ReviewHistoryDetail,
    ReviewHistoryItem,
    ReviewHistoryPage,
)

API_KEY = "test-codeguard-api-key-for-integration-tests"

API_HEADERS = {
    "X-CodeGuard-API-Key": API_KEY,
}


def make_history_item(
    *,
    status: str = "succeeded",
    analysis_id: UUID | None = None,
) -> ReviewHistoryItem:
    """Create a representative history item."""

    now = datetime.now(UTC)

    return ReviewHistoryItem(
        analysis_id=analysis_id or uuid4(),
        owner="octocat",
        repo="CodeGuard",
        pull_number=79,
        title="Add Python security smoke test",
        html_url="https://github.com/octocat/CodeGuard/pull/79",
        head_sha="abc123",
        status=status,
        files_analyzed=1,
        total_findings=1 if status in {"succeeded", "partial"} else 0,
        created_at=now,
        completed_at=now if status in {"succeeded", "partial"} else None,
    )


def make_report() -> ReviewReport:
    """Create a representative completed review report."""

    finding = ReviewFinding(
        fingerprint="a" * 64,
        rule_id="PY003",
        title="Unsafe deserialization",
        severity="high",
        confidence="medium",
        message="Unsafe pickle deserialization detected.",
        description="Untrusted pickle data can execute arbitrary code.",
        file_path="examples/pr_analysis_smoke.py",
        line_number=6,
        cwe="CWE-502",
        evidence="pickle.loads(payload)",
        remediation=(
            "Never deserialize untrusted data using pickle. "
            "Prefer safer formats such as JSON."
        ),
        references=("https://cwe.mitre.org/data/definitions/502.html",),
    )

    return ReviewReport(
        owner="octocat",
        repo="CodeGuard",
        pull_number=79,
        title="Add Python security smoke test",
        html_url="https://github.com/octocat/CodeGuard/pull/79",
        head_sha="abc123",
        findings=(finding,),
        files_analyzed=1,
    )


class FakeReviewHistoryService:
    """Mock history service for API integration tests."""

    def __init__(
        self,
        *,
        page: ReviewHistoryPage | None = None,
        detail: ReviewHistoryDetail | None = None,
    ) -> None:
        self.page = page
        self.detail = detail
        self.list_calls: list[tuple[str, int, int, str | None]] = []
        self.detail_calls: list[tuple[UUID, str]] = []

    async def list_recent(
        self,
        *,
        requester_github_user_id: str,
        limit: int = 20,
        offset: int = 0,
        status: str | None = None,
    ) -> ReviewHistoryPage:
        self.list_calls.append((requester_github_user_id, limit, offset, status))

        if self.page is not None:
            return self.page

        return ReviewHistoryPage(
            items=(),
            total=0,
            limit=limit,
            offset=offset,
        )

    async def get_detail(
        self,
        analysis_id: UUID,
        *,
        requester_github_user_id: str,
    ) -> ReviewHistoryDetail | None:
        self.detail_calls.append((analysis_id, requester_github_user_id))
        return self.detail


def create_test_client(
    history_service: FakeReviewHistoryService,
) -> tuple[TestClient, FastAPI]:
    """Create a FastAPI test client with mocked history service."""

    app = create_app(
        settings=Settings(
            _env_file=None,
            api_key=SecretStr(API_KEY),
            identity_secret=SecretStr("test-identity-secret-value-at-least-32"),
        )
    )

    app.dependency_overrides[require_github_identity] = lambda: GitHubPrincipal(
        github_user_id="123456789",
        github_login="test-user",
    )

    app.dependency_overrides[get_review_history_service] = lambda: history_service

    return TestClient(app), app


def test_history_endpoint_returns_recent_analyses() -> None:
    item = make_history_item()

    service = FakeReviewHistoryService(
        page=ReviewHistoryPage(
            items=(item,),
            total=1,
            limit=20,
            offset=0,
        )
    )

    client, app = create_test_client(service)

    try:
        with client:
            response = client.get(
                "/api/v1/reviews/history",
                headers=API_HEADERS,
            )

        assert response.status_code == 200

        data = response.json()

        assert data["total"] == 1
        assert data["limit"] == 20
        assert data["offset"] == 0
        assert len(data["items"]) == 1

        history_item = data["items"][0]

        assert history_item["analysis_id"] == str(item.analysis_id)
        assert history_item["owner"] == "octocat"
        assert history_item["repo"] == "CodeGuard"
        assert history_item["pull_number"] == 79
        assert history_item["status"] == "succeeded"
        assert history_item["total_findings"] == 1

        assert service.list_calls == [("123456789", 20, 0, None)]

    finally:
        app.dependency_overrides.clear()


def test_history_endpoint_returns_empty_history() -> None:
    service = FakeReviewHistoryService()

    client, app = create_test_client(service)

    try:
        with client:
            response = client.get(
                "/api/v1/reviews/history",
                headers=API_HEADERS,
            )

        assert response.status_code == 200
        assert response.json() == {
            "items": [],
            "total": 0,
            "limit": 20,
            "offset": 0,
        }

    finally:
        app.dependency_overrides.clear()


def test_history_endpoint_applies_pagination_and_status_filter() -> None:
    service = FakeReviewHistoryService(
        page=ReviewHistoryPage(
            items=(),
            total=25,
            limit=5,
            offset=10,
        )
    )

    client, app = create_test_client(service)

    try:
        with client:
            response = client.get(
                "/api/v1/reviews/history?limit=5&offset=10&status=failed",
                headers=API_HEADERS,
            )

        assert response.status_code == 200

        data = response.json()

        assert data["limit"] == 5
        assert data["offset"] == 10
        assert data["total"] == 25

        assert service.list_calls == [("123456789", 5, 10, "failed")]

    finally:
        app.dependency_overrides.clear()


def test_history_detail_returns_completed_report() -> None:
    item = make_history_item()
    report = make_report()

    service = FakeReviewHistoryService(
        detail=ReviewHistoryDetail(
            item=item,
            report=report,
        )
    )

    client, app = create_test_client(service)

    try:
        with client:
            response = client.get(
                f"/api/v1/reviews/history/{item.analysis_id}",
                headers=API_HEADERS,
            )

        assert response.status_code == 200

        data = response.json()

        assert data["item"]["analysis_id"] == str(item.analysis_id)
        assert data["report"]["owner"] == "octocat"
        assert data["report"]["repo"] == "CodeGuard"
        assert data["report"]["pull_number"] == 79

        assert data["report"]["total_findings"] == 1
        assert data["report"]["severity_counts"]["high"] == 1

        finding = data["report"]["findings"][0]

        assert finding["rule_id"] == "PY003"
        assert finding["file_path"] == "examples/pr_analysis_smoke.py"
        assert finding["line_number"] == 6
        assert finding["evidence"] == "pickle.loads(payload)"

        assert service.detail_calls == [(item.analysis_id, "123456789")]

    finally:
        app.dependency_overrides.clear()


def test_history_detail_returns_null_report_for_incomplete_analysis() -> None:
    item = make_history_item(status="failed")

    service = FakeReviewHistoryService(
        detail=ReviewHistoryDetail(
            item=item,
            report=None,
        )
    )

    client, app = create_test_client(service)

    try:
        with client:
            response = client.get(
                f"/api/v1/reviews/history/{item.analysis_id}",
                headers=API_HEADERS,
            )

        assert response.status_code == 200

        data = response.json()

        assert data["item"]["status"] == "failed"
        assert data["report"] is None

    finally:
        app.dependency_overrides.clear()


def test_history_detail_returns_404_when_analysis_is_missing() -> None:
    service = FakeReviewHistoryService(detail=None)
    analysis_id = uuid4()

    client, app = create_test_client(service)

    try:
        with client:
            response = client.get(
                f"/api/v1/reviews/history/{analysis_id}",
                headers=API_HEADERS,
            )

        assert response.status_code == 404
        assert response.json()["detail"] == "Review history entry not found."

    finally:
        app.dependency_overrides.clear()


def test_history_endpoint_rejects_missing_api_key() -> None:
    service = FakeReviewHistoryService()

    client, app = create_test_client(service)

    try:
        with client:
            response = client.get("/api/v1/reviews/history")

        assert response.status_code == 401
        assert service.list_calls == []

    finally:
        app.dependency_overrides.clear()


def test_history_endpoints_reject_missing_identity() -> None:
    service = FakeReviewHistoryService()
    client, app = create_test_client(service)

    # Remove the mock so the real identity validation runs.
    app.dependency_overrides.pop(require_github_identity, None)

    try:
        with client:
            list_response = client.get(
                "/api/v1/reviews/history",
                headers=API_HEADERS,
            )

            detail_response = client.get(
                f"/api/v1/reviews/history/{uuid4()}",
                headers=API_HEADERS,
            )

        assert list_response.status_code == 401
        assert detail_response.status_code == 401

        # Neither endpoint should reach the history service.
        assert service.list_calls == []
        assert service.detail_calls == []

    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "query",
    [
        "?limit=0",
        "?limit=101",
        "?offset=-1",
        "?status=unknown",
    ],
)
def test_history_endpoint_rejects_invalid_query_parameters(
    query: str,
) -> None:
    service = FakeReviewHistoryService()

    client, app = create_test_client(service)

    try:
        with client:
            response = client.get(
                f"/api/v1/reviews/history{query}",
                headers=API_HEADERS,
            )

        assert response.status_code == 422
        assert service.list_calls == []

    finally:
        app.dependency_overrides.clear()


def test_history_detail_rejects_invalid_uuid() -> None:
    service = FakeReviewHistoryService()

    client, app = create_test_client(service)

    try:
        with client:
            response = client.get(
                "/api/v1/reviews/history/not-a-valid-uuid",
                headers=API_HEADERS,
            )

        assert response.status_code == 422
        assert service.detail_calls == []

    finally:
        app.dependency_overrides.clear()
