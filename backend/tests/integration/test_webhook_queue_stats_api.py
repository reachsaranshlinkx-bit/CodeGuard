import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from codeguard.core.config import Settings
from codeguard.main import create_app
from codeguard.webhooks.job_queue import WebhookJobQueue

API_KEY = "test-codeguard-queue-stats-api-key"
ENDPOINT = "/api/v1/webhooks/queue/stats"


@pytest.fixture
def app(tmp_path: Path) -> Iterator[FastAPI]:
    settings = Settings(
        _env_file=None,
        api_key=SecretStr(API_KEY),
        webhook_database_path=tmp_path / "webhook_jobs.sqlite3",
    )

    application = create_app(settings=settings)

    yield application

    application.dependency_overrides.clear()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def enqueue_test_job(
    queue: WebhookJobQueue,
    *,
    delivery_id: str,
    pull_number: int,
) -> None:
    """Create a webhook job for API integration testing."""

    queue.enqueue_job(
        delivery_id=delivery_id,
        event="pull_request",
        action="opened",
        owner="octocat",
        repo="CodeGuard",
        pull_number=pull_number,
    )


def test_returns_zero_statistics_for_empty_queue(
    client: TestClient,
) -> None:
    response = client.get(
        ENDPOINT,
        headers={"X-CodeGuard-API-Key": API_KEY},
    )

    assert response.status_code == 200
    assert response.json() == {
        "queued": 0,
        "processing": 0,
        "completed": 0,
        "failed": 0,
        "expired_processing": 0,
        "total": 0,
    }


def test_returns_correct_statistics_for_mixed_queue(
    app: FastAPI,
    client: TestClient,
) -> None:
    queue = app.state.webhook_job_queue

    # Create one processing job.
    enqueue_test_job(
        queue,
        delivery_id="stats-processing",
        pull_number=42,
    )

    processing_job = queue.claim_next_job()

    assert processing_job is not None
    assert processing_job.delivery_id == "stats-processing"

    # Create and complete another job.
    enqueue_test_job(
        queue,
        delivery_id="stats-completed",
        pull_number=43,
    )

    completed_job = queue.claim_next_job()

    assert completed_job is not None
    assert completed_job.delivery_id == "stats-completed"

    queue.complete_job(
        completed_job.delivery_id,
        attempt=completed_job.attempts,
    )

    # Create a permanently failed job.
    enqueue_test_job(
        queue,
        delivery_id="stats-failed",
        pull_number=44,
    )

    failed_job = queue.claim_next_job()

    assert failed_job is not None
    assert failed_job.delivery_id == "stats-failed"

    queue.fail_job(
        failed_job.delivery_id,
        attempt=failed_job.attempts,
        error="Expected integration test failure",
        retry_delay_seconds=0,
        max_attempts=1,
    )

    # Leave one job queued.
    enqueue_test_job(
        queue,
        delivery_id="stats-queued",
        pull_number=45,
    )

    # Simulate an expired processing lease.
    with sqlite3.connect(queue.database_path) as connection:
        connection.execute(
            """
            UPDATE webhook_jobs
            SET lease_expires_at = ?
            WHERE delivery_id = ?
            """,
            (
                "2000-01-01T00:00:00+00:00",
                processing_job.delivery_id,
            ),
        )

    response = client.get(
        ENDPOINT,
        headers={"X-CodeGuard-API-Key": API_KEY},
    )

    assert response.status_code == 200
    assert response.json() == {
        "queued": 1,
        "processing": 1,
        "completed": 1,
        "failed": 1,
        "expired_processing": 1,
        "total": 4,
    }


def test_statistics_endpoint_does_not_modify_queue(
    app: FastAPI,
    client: TestClient,
) -> None:
    queue = app.state.webhook_job_queue

    enqueue_test_job(
        queue,
        delivery_id="stats-read-only",
        pull_number=50,
    )

    claimed = queue.claim_next_job()

    assert claimed is not None

    with sqlite3.connect(queue.database_path) as connection:
        connection.execute(
            """
            UPDATE webhook_jobs
            SET lease_expires_at = ?
            WHERE delivery_id = ?
            """,
            (
                "2000-01-01T00:00:00+00:00",
                claimed.delivery_id,
            ),
        )

    before = queue.get_job(claimed.delivery_id)

    response = client.get(
        ENDPOINT,
        headers={"X-CodeGuard-API-Key": API_KEY},
    )

    after = queue.get_job(claimed.delivery_id)

    assert response.status_code == 200
    assert before is not None
    assert after == before


def test_rejects_missing_api_key(
    client: TestClient,
) -> None:
    response = client.get(ENDPOINT)

    assert response.status_code == 401


def test_rejects_invalid_api_key(
    client: TestClient,
) -> None:
    response = client.get(
        ENDPOINT,
        headers={
            "X-CodeGuard-API-Key": "incorrect-test-key",
        },
    )

    assert response.status_code == 401


def test_fails_when_api_key_is_not_configured(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        webhook_database_path=tmp_path / "missing_api_key.sqlite3",
    )

    application = create_app(settings=settings)

    with TestClient(application) as test_client:
        response = test_client.get(
            ENDPOINT,
            headers={"X-CodeGuard-API-Key": API_KEY},
        )

    assert response.status_code == 503
