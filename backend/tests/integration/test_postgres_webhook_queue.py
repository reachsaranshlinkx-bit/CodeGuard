from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from codeguard.db.models import WebhookJobRecord
from codeguard.db.repositories.webhook_job import WebhookJobRepository
from codeguard.webhooks.async_queue import AsyncWebhookJobQueueProtocol
from codeguard.webhooks.job_queue import WebhookJob
from codeguard.webhooks.postgres_queue import PostgresWebhookJobQueueAdapter


@dataclass(frozen=True, slots=True)
class QueueHarness:
    """Isolated PostgreSQL queue resources for one integration test."""

    queue: PostgresWebhookJobQueueAdapter
    session_factory: async_sessionmaker[AsyncSession]
    prefix: str

    def delivery_id(self, suffix: str) -> str:
        return f"{self.prefix}-{suffix}"


@pytest.fixture
async def queue_harness(
    postgres_engine: AsyncEngine,
) -> AsyncIterator[QueueHarness]:
    """Create a queue adapter and clean up its committed test records."""

    session_factory = async_sessionmaker(
        postgres_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    prefix = f"pg-adapter-{uuid4().hex}"

    harness = QueueHarness(
        queue=PostgresWebhookJobQueueAdapter(session_factory),
        session_factory=session_factory,
        prefix=prefix,
    )

    try:
        yield harness
    finally:
        async with session_factory.begin() as session:
            await session.execute(
                delete(WebhookJobRecord).where(
                    WebhookJobRecord.delivery_id.like(f"{prefix}-%")
                )
            )


async def _enqueue(
    harness: QueueHarness,
    suffix: str,
) -> WebhookJob:
    """Enqueue a uniquely identified test job."""

    return await harness.queue.enqueue_job(
        delivery_id=harness.delivery_id(suffix),
        event="pull_request",
        action="opened",
        owner="test-owner",
        repo="test-repo",
        pull_number=42,
    )


async def test_postgres_queue_implements_async_protocol(
    queue_harness: QueueHarness,
) -> None:
    assert isinstance(
        queue_harness.queue,
        AsyncWebhookJobQueueProtocol,
    )


async def test_postgres_queue_persists_and_retrieves_job(
    queue_harness: QueueHarness,
) -> None:
    delivery_id = queue_harness.delivery_id("retrieve")

    created = await _enqueue(queue_harness, "retrieve")
    retrieved = await queue_harness.queue.get_job(delivery_id)

    assert retrieved is not None
    assert retrieved == created

    assert retrieved.status == "queued"
    assert retrieved.attempts == 0
    assert retrieved.event == "pull_request"
    assert retrieved.action == "opened"
    assert retrieved.owner == "test-owner"
    assert retrieved.repo == "test-repo"
    assert retrieved.pull_number == 42

    assert datetime.fromisoformat(retrieved.created_at).tzinfo is not None
    assert datetime.fromisoformat(retrieved.updated_at).tzinfo is not None
    assert datetime.fromisoformat(retrieved.available_at).tzinfo is not None
    assert retrieved.lease_expires_at is None

    assert (
        await queue_harness.queue.get_job(queue_harness.delivery_id("missing")) is None
    )


async def test_postgres_queue_enqueue_is_idempotent(
    queue_harness: QueueHarness,
) -> None:
    first = await _enqueue(queue_harness, "duplicate")

    second = await queue_harness.queue.enqueue_job(
        delivery_id=first.delivery_id,
        event="pull_request",
        action="opened",
        owner="test-owner",
        repo="test-repo",
        pull_number=42,
    )

    assert second == first


async def test_postgres_queue_rejects_conflicting_delivery(
    queue_harness: QueueHarness,
) -> None:
    job = await _enqueue(queue_harness, "conflict")

    with pytest.raises(ValueError, match="different job data"):
        await queue_harness.queue.enqueue_job(
            delivery_id=job.delivery_id,
            event="pull_request",
            action="closed",
            owner="test-owner",
            repo="test-repo",
            pull_number=42,
        )


async def test_postgres_queue_renews_and_completes_job(
    queue_harness: QueueHarness,
) -> None:
    job = await _enqueue(queue_harness, "complete")

    claimed = await queue_harness.queue.claim_next_job(
        lease_seconds=60,
    )

    assert claimed is not None
    assert claimed.delivery_id == job.delivery_id
    assert claimed.status == "processing"
    assert claimed.attempts == 1
    assert claimed.lease_expires_at is not None

    original_expiry = datetime.fromisoformat(claimed.lease_expires_at)

    await queue_harness.queue.renew_job_lease(
        job.delivery_id,
        attempt=claimed.attempts,
        lease_seconds=600,
    )

    renewed = await queue_harness.queue.get_job(job.delivery_id)

    assert renewed is not None
    assert renewed.lease_expires_at is not None
    assert datetime.fromisoformat(renewed.lease_expires_at) > original_expiry

    await queue_harness.queue.complete_job(
        job.delivery_id,
        attempt=claimed.attempts,
    )

    completed = await queue_harness.queue.get_job(job.delivery_id)

    assert completed is not None
    assert completed.status == "completed"
    assert completed.lease_expires_at is None
    assert completed.last_error is None


async def test_postgres_queue_retries_and_permanently_fails_jobs(
    queue_harness: QueueHarness,
) -> None:
    retry_job = await _enqueue(queue_harness, "retry")

    retry_claim = await queue_harness.queue.claim_next_job()

    assert retry_claim is not None
    assert retry_claim.delivery_id == retry_job.delivery_id

    before_failure = datetime.now(UTC)

    await queue_harness.queue.fail_job(
        retry_job.delivery_id,
        attempt=retry_claim.attempts,
        error="  Temporary GitHub API failure  ",
        retry_delay_seconds=120,
        max_attempts=5,
    )

    retried = await queue_harness.queue.get_job(retry_job.delivery_id)

    assert retried is not None
    assert retried.status == "queued"
    assert retried.last_error == "Temporary GitHub API failure"
    assert retried.lease_expires_at is None
    assert retried.available_at is not None
    assert datetime.fromisoformat(retried.available_at) >= before_failure + timedelta(
        seconds=110
    )

    # Use an independent job for the terminal failure case.
    terminal_job = await _enqueue(queue_harness, "terminal")

    terminal_claim = await queue_harness.queue.claim_next_job(
        max_attempts=1,
    )

    assert terminal_claim is not None
    assert terminal_claim.delivery_id == terminal_job.delivery_id

    await queue_harness.queue.fail_job(
        terminal_job.delivery_id,
        attempt=terminal_claim.attempts,
        error="Permanent failure",
        max_attempts=1,
    )

    terminal = await queue_harness.queue.get_job(terminal_job.delivery_id)

    assert terminal is not None
    assert terminal.status == "failed"
    assert terminal.lease_expires_at is None
    assert terminal.last_error == "Permanent failure"


async def test_postgres_queue_rejects_stale_worker_attempt(
    queue_harness: QueueHarness,
) -> None:
    job = await _enqueue(queue_harness, "stale")

    first_claim = await queue_harness.queue.claim_next_job()

    assert first_claim is not None
    assert first_claim.delivery_id == job.delivery_id
    assert first_claim.attempts == 1

    # Simulate an expired lease in a committed database transaction.
    async with queue_harness.session_factory.begin() as session:
        await session.execute(
            update(WebhookJobRecord)
            .where(WebhookJobRecord.delivery_id == job.delivery_id)
            .values(lease_expires_at=datetime(2000, 1, 1, tzinfo=UTC))
        )

    second_claim = await queue_harness.queue.claim_next_job()

    assert second_claim is not None
    assert second_claim.delivery_id == job.delivery_id
    assert second_claim.attempts == 2

    with pytest.raises(ValueError, match="attempt is no longer current"):
        await queue_harness.queue.renew_job_lease(
            job.delivery_id,
            attempt=1,
        )

    with pytest.raises(ValueError, match="attempt is no longer current"):
        await queue_harness.queue.complete_job(
            job.delivery_id,
            attempt=1,
        )

    with pytest.raises(ValueError, match="attempt is no longer current"):
        await queue_harness.queue.fail_job(
            job.delivery_id,
            attempt=1,
            error="Stale worker failure",
        )

    current = await queue_harness.queue.get_job(job.delivery_id)

    assert current is not None
    assert current.status == "processing"
    assert current.attempts == 2


async def test_postgres_queue_returns_correct_statistics(
    queue_harness: QueueHarness,
) -> None:
    queued = await _enqueue(queue_harness, "stats-queued")

    # Keep this job queued and unavailable.
    async with queue_harness.session_factory.begin() as session:
        await session.execute(
            update(WebhookJobRecord)
            .where(WebhookJobRecord.delivery_id == queued.delivery_id)
            .values(available_at=datetime(2099, 1, 1, tzinfo=UTC))
        )

    # Create one active processing job.
    processing = await _enqueue(queue_harness, "stats-processing")
    active_claim = await queue_harness.queue.claim_next_job()

    assert active_claim is not None
    assert active_claim.delivery_id == processing.delivery_id

    # Create and complete another job.
    completed = await _enqueue(queue_harness, "stats-completed")
    completed_claim = await queue_harness.queue.claim_next_job()

    assert completed_claim is not None
    assert completed_claim.delivery_id == completed.delivery_id

    await queue_harness.queue.complete_job(
        completed.delivery_id,
        attempt=completed_claim.attempts,
    )

    # Create a permanently failed job.
    failed = await _enqueue(queue_harness, "stats-failed")
    failed_claim = await queue_harness.queue.claim_next_job(
        max_attempts=1,
    )

    assert failed_claim is not None
    assert failed_claim.delivery_id == failed.delivery_id

    await queue_harness.queue.fail_job(
        failed.delivery_id,
        attempt=failed_claim.attempts,
        error="Permanent failure",
        max_attempts=1,
    )

    # Create another processing job and expire its lease.
    expired = await _enqueue(queue_harness, "stats-expired")
    expired_claim = await queue_harness.queue.claim_next_job()

    assert expired_claim is not None
    assert expired_claim.delivery_id == expired.delivery_id

    async with queue_harness.session_factory.begin() as session:
        await session.execute(
            update(WebhookJobRecord)
            .where(WebhookJobRecord.delivery_id == expired.delivery_id)
            .values(lease_expires_at=datetime(2000, 1, 1, tzinfo=UTC))
        )

    stats = await queue_harness.queue.get_queue_stats()

    assert stats.queued == 1
    assert stats.processing == 2
    assert stats.completed == 1
    assert stats.failed == 1
    assert stats.expired_processing == 1
    assert stats.total == 5


async def test_postgres_queue_allows_only_one_concurrent_claim(
    queue_harness: QueueHarness,
) -> None:
    job = await _enqueue(queue_harness, "concurrent")

    barrier = asyncio.Barrier(2)

    async def attempt_claim() -> WebhookJob | None:
        await barrier.wait()
        return await queue_harness.queue.claim_next_job()

    results = await asyncio.wait_for(
        asyncio.gather(
            attempt_claim(),
            attempt_claim(),
        ),
        timeout=15,
    )

    successful_claims = [result for result in results if result is not None]

    assert len(successful_claims) == 1
    assert successful_claims[0].delivery_id == job.delivery_id


async def test_postgres_queue_rolls_back_failed_enqueue(
    queue_harness: QueueHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delivery_id = queue_harness.delivery_id("rollback")
    original_enqueue = WebhookJobRepository.enqueue_job

    async def enqueue_then_fail(
        repository: WebhookJobRepository,
        *,
        delivery_id: str,
        event: str,
        action: str,
        owner: str,
        repo: str,
        pull_number: int,
    ) -> WebhookJobRecord:
        await original_enqueue(
            repository,
            delivery_id=delivery_id,
            event=event,
            action=action,
            owner=owner,
            repo=repo,
            pull_number=pull_number,
        )

        raise RuntimeError("Simulated failure after database insertion.")

    monkeypatch.setattr(
        WebhookJobRepository,
        "enqueue_job",
        enqueue_then_fail,
    )

    with pytest.raises(RuntimeError, match="Simulated failure"):
        await queue_harness.queue.enqueue_job(
            delivery_id=delivery_id,
            event="pull_request",
            action="opened",
            owner="test-owner",
            repo="test-repo",
            pull_number=42,
        )

    # The adapter's transaction must have rolled back the insertion.
    assert await queue_harness.queue.get_job(delivery_id) is None
