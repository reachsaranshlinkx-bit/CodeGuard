from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from codeguard.core.config import Settings
from codeguard.main import create_app


def create_test_app(
    tmp_path: Path,
    environment: Literal["development", "production"],
) -> FastAPI:
    """Create an application with isolated test storage."""

    settings = Settings(
        _env_file=None,
        environment=environment,
        debug=False,
        api_key=SecretStr("test-api-key"),
        github_token=SecretStr("test-github-token"),
        github_webhook_secret=SecretStr("test-webhook-secret"),
        webhook_database_path=tmp_path / f"{environment}.sqlite3",
    )

    return create_app(settings=settings)


def test_documentation_endpoints_are_enabled_in_development(
    tmp_path: Path,
) -> None:
    app = create_test_app(tmp_path, "development")

    with TestClient(app) as client:
        for endpoint in ("/docs", "/redoc", "/openapi.json"):
            response = client.get(endpoint)
            assert response.status_code == 200, endpoint


def test_documentation_endpoints_are_disabled_in_production(
    tmp_path: Path,
) -> None:
    app = create_test_app(tmp_path, "production")

    with TestClient(app) as client:
        for endpoint in ("/docs", "/redoc", "/openapi.json"):
            response = client.get(endpoint)
            assert response.status_code == 404, endpoint
