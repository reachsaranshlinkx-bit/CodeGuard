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
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

import codeguard.main as main
from codeguard.core.config import Settings
from codeguard.db.models import WebhookJobRecord
from codeguard.webhooks.postgres_queue import (
    PostgresWebhookJobQueueAdapter,
)

SECRET = "test-postgres-webhook-worker-secret"


class FakeGitHubClient:
    """Avoid real GitHub API calls during the integration test."""

    def __init__(self, token: str | None = None) -> None:
        self.token = token
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class FakeReviewProcessor:
    """Record the review request processed by the background worker."""

    def __init__(
        self,
        *,
        workflow_service,
        recovery_service,
        github_client,
        publishing_enabled: bool,
    ) -> None:
        self.workflow_service = workflow_service
        self.recovery_service = recovery_service
        self.github_client = github_client
        self.publishing_enabled = publishing_enabled

        self.arguments: tuple[str, str, int] | None = None
        self.delivery_id: str | None = None

        self.processing_calls = 0
        self.fail_first_attempt = False
        self.first_attempt_failed = False

        self.processed_event = asyncio.Event()

    async def process(
        self,
        *,
        owner: str,
        repo: str,
        pull_number: int,
        delivery_id: str | None = None,
    ) -> None:
        self.processing_calls += 1

        # Simulate a temporary failure on the first attempt.
        if self.fail_first_attempt and self.processing_calls == 1:
            self.first_attempt_failed = True
            raise RuntimeError("Temporary processing failure")

        # Record successful processing.
        self.arguments = (owner, repo, pull_number)
        self.delivery_id = delivery_id

        # Signal the test only after successful processing.
        self.processed_event.set()


async def test_signed_webhook_is_processed_using_postgres_queue(
    postgres_engine: AsyncEngine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise HTTP webhook ingestion through PostgreSQL worker completion."""

    session_factory = async_sessionmaker(
        postgres_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    # Reuse the real PostgreSQL test engine in application startup.
    monkeypatch.setattr(
        main,
        "create_database_engine",
        lambda database_url: postgres_engine,
    )
    monkeypatch.setattr(
        main,
        "create_session_factory",
        lambda engine: session_factory,
    )

    created_clients: list[FakeGitHubClient] = []
    processors: list[FakeReviewProcessor] = []

    def fake_client_factory(
        token: str | None = None,
    ) -> FakeGitHubClient:
        client = FakeGitHubClient(token=token)
        created_clients.append(client)
        return client

    def fake_processor_factory(
        *,
        workflow_service,
        recovery_service,
        github_client,
        publishing_enabled: bool,
    ) -> FakeReviewProcessor:
        processor = FakeReviewProcessor(
            workflow_service=workflow_service,
            recovery_service=recovery_service,
            github_client=github_client,
            publishing_enabled=publishing_enabled,
        )
        processors.append(processor)
        return processor

    monkeypatch.setattr(
        main,
        "GitHubClient",
        fake_client_factory,
    )
    monkeypatch.setattr(
        main,
        "WebhookReviewProcessor",
        fake_processor_factory,
    )

    delivery_id = f"postgres-worker-{uuid4().hex}"

    settings = Settings(
        _env_file=None,
        environment="testing",
        database_url=SecretStr(
            postgres_engine.url.render_as_string(hide_password=True)
        ),
        webhook_job_queue_backend="postgres",
        webhook_worker_enabled=True,
        webhook_worker_poll_interval_seconds=1,
        webhook_database_path=tmp_path / "postgres-worker.sqlite3",
        github_webhook_secret=SecretStr(SECRET),
    )

    app = main.create_app(settings=settings)

    payload = {
        "action": "opened",
        "repository": {
            "name": "CodeGuard",
            "owner": {
                "login": "octocat",
            },
        },
        "pull_request": {
            "number": 42,
        },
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
            try:
                # Confirm the application selected PostgreSQL.
                assert isinstance(
                    app.state.webhook_job_queue_port,
                    PostgresWebhookJobQueueAdapter,
                )
                assert app.state.webhook_job_queue is None
                assert app.state.database_engine is postgres_engine
                assert app.state.database_session_factory is session_factory
                assert app.state.webhook_worker is not None

                queue = app.state.webhook_job_queue_port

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

                assert len(processors) == 1
                processor = processors[0]

                await asyncio.wait_for(
                    processor.processed_event.wait(),
                    timeout=5,
                )

                assert processor.arguments == (
                    "octocat",
                    "CodeGuard",
                    42,
                )
                assert processor.delivery_id == delivery_id

                # Wait until the worker has committed completion.
                deadline = asyncio.get_running_loop().time() + 5
                job = await queue.get_job(delivery_id)

                while (
                    job is not None
                    and job.status != "completed"
                    and asyncio.get_running_loop().time() < deadline
                ):
                    await asyncio.sleep(0.02)
                    job = await queue.get_job(delivery_id)

                assert job is not None
                assert job.delivery_id == delivery_id
                assert job.status == "completed"
                assert job.attempts == 1
                assert job.lease_expires_at is None
                assert job.last_error is None

                assert processor.recovery_service is not None

                # Remove this committed integration-test record.
                async with session_factory.begin() as session:
                    await session.execute(
                        delete(WebhookJobRecord).where(
                            WebhookJobRecord.delivery_id == delivery_id
                        )
                    )

            finally:
                # Ensure cleanup even if an assertion fails.
                async with session_factory.begin() as session:
                    await session.execute(
                        delete(WebhookJobRecord).where(
                            WebhookJobRecord.delivery_id == delivery_id
                        )
                    )

    finally:
        # Confirm application shutdown closed its GitHub client.
        assert len(created_clients) == 1
        assert created_clients[0].closed is True


async def test_postgres_webhook_worker_retries_failed_processing(
    postgres_engine: AsyncEngine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify PostgreSQL worker retries a temporary processing failure."""

    session_factory = async_sessionmaker(
        postgres_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    monkeypatch.setattr(
        main,
        "create_database_engine",
        lambda database_url: postgres_engine,
    )
    monkeypatch.setattr(
        main,
        "create_session_factory",
        lambda engine: session_factory,
    )

    created_clients: list[FakeGitHubClient] = []
    processors: list[FakeReviewProcessor] = []

    def fake_client_factory(
        token: str | None = None,
    ) -> FakeGitHubClient:
        client = FakeGitHubClient(token=token)
        created_clients.append(client)
        return client

    def fake_processor_factory(
        *,
        workflow_service,
        recovery_service,
        github_client,
        publishing_enabled: bool,
    ) -> FakeReviewProcessor:
        processor = FakeReviewProcessor(
            workflow_service=workflow_service,
            recovery_service=recovery_service,
            github_client=github_client,
            publishing_enabled=publishing_enabled,
        )
        processors.append(processor)
        return processor

    monkeypatch.setattr(
        main,
        "GitHubClient",
        fake_client_factory,
    )
    monkeypatch.setattr(
        main,
        "WebhookReviewProcessor",
        fake_processor_factory,
    )

    delivery_id = f"postgres-retry-worker-{uuid4().hex}"

    settings = Settings(
        _env_file=None,
        environment="testing",
        database_url=SecretStr(
            postgres_engine.url.render_as_string(hide_password=True)
        ),
        webhook_job_queue_backend="postgres",
        webhook_worker_enabled=True,
        webhook_worker_poll_interval_seconds=1,
        webhook_worker_max_attempts=3,
        webhook_worker_retry_delay_seconds=0,
        webhook_database_path=tmp_path / "postgres-retry-worker.sqlite3",
        github_webhook_secret=SecretStr(SECRET),
    )

    app = main.create_app(settings=settings)

    payload = {
        "action": "opened",
        "repository": {
            "name": "CodeGuard",
            "owner": {
                "login": "octocat",
            },
        },
        "pull_request": {
            "number": 42,
        },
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
            try:
                # Confirm PostgreSQL queue initialization.
                assert isinstance(
                    app.state.webhook_job_queue_port,
                    PostgresWebhookJobQueueAdapter,
                )
                assert app.state.webhook_job_queue is None
                assert app.state.database_engine is postgres_engine
                assert app.state.database_session_factory is session_factory
                assert app.state.webhook_worker is not None

                assert len(processors) == 1
                processor = processors[0]

                # Activate the simulated first-attempt failure.
                processor.fail_first_attempt = True

                queue = app.state.webhook_job_queue_port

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

                # The event is set only after successful processing.
                await asyncio.wait_for(
                    processor.processed_event.wait(),
                    timeout=15,
                )

                # Verify that the first attempt really failed
                # and the second attempt succeeded.
                assert processor.first_attempt_failed is True
                assert processor.processing_calls == 2

                assert processor.arguments == (
                    "octocat",
                    "CodeGuard",
                    42,
                )
                assert processor.delivery_id == delivery_id

                # Wait for the worker to commit completion.
                deadline = asyncio.get_running_loop().time() + 5
                job = await queue.get_job(delivery_id)

                while (
                    job is not None
                    and job.status != "completed"
                    and asyncio.get_running_loop().time() < deadline
                ):
                    await asyncio.sleep(0.02)
                    job = await queue.get_job(delivery_id)

                assert job is not None
                assert job.delivery_id == delivery_id
                assert job.status == "completed"
                assert job.attempts == 2
                assert job.lease_expires_at is None
                assert job.last_error is None

                assert processor.recovery_service is not None

            finally:
                # Remove the committed integration-test record.
                async with session_factory.begin() as session:
                    await session.execute(
                        delete(WebhookJobRecord).where(
                            WebhookJobRecord.delivery_id == delivery_id
                        )
                    )

    finally:
        assert len(created_clients) == 1
        assert created_clients[0].closed is True


async def test_new_application_instance_recovers_expired_postgres_webhook_job(
    postgres_engine: AsyncEngine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify a new worker recovers a job abandoned by a crashed worker."""

    session_factory = async_sessionmaker(
        postgres_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    # Reuse the real PostgreSQL test engine.
    monkeypatch.setattr(
        main,
        "create_database_engine",
        lambda database_url: postgres_engine,
    )
    monkeypatch.setattr(
        main,
        "create_session_factory",
        lambda engine: session_factory,
    )

    delivery_id = f"postgres-restart-worker-{uuid4().hex}"

    # Seed a durable job and simulate the original worker claiming it.
    original_queue = PostgresWebhookJobQueueAdapter(session_factory)

    created_clients: list[FakeGitHubClient] = []
    processors: list[FakeReviewProcessor] = []

    def fake_client_factory(
        token: str | None = None,
    ) -> FakeGitHubClient:
        client = FakeGitHubClient(token=token)
        created_clients.append(client)
        return client

    def fake_processor_factory(
        *,
        workflow_service,
        recovery_service,
        github_client,
        publishing_enabled: bool,
    ) -> FakeReviewProcessor:
        processor = FakeReviewProcessor(
            workflow_service=workflow_service,
            recovery_service=recovery_service,
            github_client=github_client,
            publishing_enabled=publishing_enabled,
        )
        processors.append(processor)
        return processor

    monkeypatch.setattr(
        main,
        "GitHubClient",
        fake_client_factory,
    )
    monkeypatch.setattr(
        main,
        "WebhookReviewProcessor",
        fake_processor_factory,
    )

    try:
        # Step 1: Create a job in PostgreSQL.
        queued_job = await original_queue.enqueue_job(
            delivery_id=delivery_id,
            event="pull_request",
            action="opened",
            owner="octocat",
            repo="CodeGuard",
            pull_number=42,
        )

        assert queued_job.status == "queued"
        assert queued_job.attempts == 0

        # Step 2: Simulate the original worker claiming the job.
        original_claim = await original_queue.claim_next_job(
            lease_seconds=300,
            max_attempts=3,
        )

        assert original_claim is not None
        assert original_claim.delivery_id == delivery_id
        assert original_claim.status == "processing"
        assert original_claim.attempts == 1
        assert original_claim.lease_expires_at is not None

        # Step 3: Simulate a crashed worker by expiring its lease.
        async with session_factory.begin() as session:
            await session.execute(
                update(WebhookJobRecord)
                .where(WebhookJobRecord.delivery_id == delivery_id)
                .values(
                    lease_expires_at=datetime(
                        2000,
                        1,
                        1,
                        tzinfo=UTC,
                    )
                )
            )

        # Confirm the expired job is durably stored.
        expired_job = await original_queue.get_job(delivery_id)

        assert expired_job is not None
        assert expired_job.status == "processing"
        assert expired_job.attempts == 1
        assert expired_job.lease_expires_at is not None

        stats = await original_queue.get_queue_stats()
        assert stats.expired_processing == 1

        # Step 4: Start a new application instance with its worker enabled.
        settings = Settings(
            _env_file=None,
            environment="testing",
            database_url=SecretStr(
                postgres_engine.url.render_as_string(hide_password=True)
            ),
            webhook_job_queue_backend="postgres",
            webhook_worker_enabled=True,
            webhook_worker_poll_interval_seconds=1,
            webhook_worker_max_attempts=3,
            webhook_worker_retry_delay_seconds=0,
            webhook_database_path=(tmp_path / "postgres-restart-worker.sqlite3"),
            github_webhook_secret=SecretStr(SECRET),
        )

        app = main.create_app(settings=settings)

        async with app.router.lifespan_context(app):
            # Verify the new application uses PostgreSQL.
            assert isinstance(
                app.state.webhook_job_queue_port,
                PostgresWebhookJobQueueAdapter,
            )
            assert app.state.webhook_job_queue is None
            assert app.state.database_engine is postgres_engine
            assert app.state.database_session_factory is session_factory
            assert app.state.webhook_worker is not None

            assert len(processors) == 1
            processor = processors[0]

            queue = app.state.webhook_job_queue_port

            # Step 5: Wait for the new worker to process the recovered job.
            await asyncio.wait_for(
                processor.processed_event.wait(),
                timeout=15,
            )

            assert processor.arguments == (
                "octocat",
                "CodeGuard",
                42,
            )
            assert processor.delivery_id == delivery_id
            assert processor.processing_calls == 1
            assert processor.first_attempt_failed is False
            assert processor.recovery_service is not None

            # Wait for the completion transaction to commit.
            deadline = asyncio.get_running_loop().time() + 5
            recovered_job = await queue.get_job(delivery_id)

            while (
                recovered_job is not None
                and recovered_job.status != "completed"
                and asyncio.get_running_loop().time() < deadline
            ):
                await asyncio.sleep(0.02)
                recovered_job = await queue.get_job(delivery_id)

            # Step 6: Verify the recovered job's final database state.
            assert recovered_job is not None
            assert recovered_job.delivery_id == delivery_id
            assert recovered_job.status == "completed"
            assert recovered_job.attempts == 2
            assert recovered_job.lease_expires_at is None
            assert recovered_job.last_error is None

    finally:
        # Always remove the integration-test record.
        async with session_factory.begin() as session:
            await session.execute(
                delete(WebhookJobRecord).where(
                    WebhookJobRecord.delivery_id == delivery_id
                )
            )

    # Verify application shutdown closed the GitHub client.
    assert len(created_clients) == 1
    assert created_clients[0].closed is True
