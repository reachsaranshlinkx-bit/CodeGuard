from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from codeguard.core.config import Settings
from codeguard.main import create_app


def create_health_test_app(tmp_path: Path) -> FastAPI:
    """Create an isolated application for health endpoint tests."""

    settings = Settings(
        _env_file=None,
        environment="development",
        debug=False,
        api_key=SecretStr("test-api-key"),
        github_token=SecretStr("test-github-token"),
        github_webhook_secret=SecretStr("test-webhook-secret"),
        database_url=None,
        webhook_job_queue_backend="sqlite",
        webhook_worker_enabled=False,
        webhook_database_path=tmp_path / "health-test.sqlite3",
    )

    return create_app(settings=settings)


def test_health_endpoint_returns_200(tmp_path: Path) -> None:
    """Verify that the health endpoint returns HTTP 200."""

    app = create_health_test_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200


def test_health_endpoint_returns_expected_response(
    tmp_path: Path,
) -> None:
    """Verify the health endpoint response payload."""

    app = create_health_test_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.json() == {
        "status": "healthy",
        "service": "CodeGuard API",
    }


def test_health_endpoint_returns_json(tmp_path: Path) -> None:
    """Verify that the endpoint returns JSON."""

    app = create_health_test_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.headers["content-type"].startswith("application/json")
