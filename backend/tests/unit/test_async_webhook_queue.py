import asyncio
import threading
from pathlib import Path

import pytest

from codeguard.webhooks.async_queue import (
    AsyncWebhookJobQueueProtocol,
    SQLiteWebhookJobQueueAdapter,
)
from codeguard.webhooks.job_queue import (
    WebhookJob,
    WebhookJobQueue,
)


@pytest.fixture
def queue(tmp_path: Path) -> WebhookJobQueue:
    return WebhookJobQueue(tmp_path / "async_webhook_jobs.sqlite3")


@pytest.fixture
def adapter(
    queue: WebhookJobQueue,
) -> SQLiteWebhookJobQueueAdapter:
    return SQLiteWebhookJobQueueAdapter(queue)


async def enqueue_test_job(
    adapter: SQLiteWebhookJobQueueAdapter,
    delivery_id: str = "async-delivery-001",
) -> WebhookJob:
    return await adapter.enqueue_job(
        delivery_id=delivery_id,
        event="pull_request",
        action="opened",
        owner="octocat",
        repo="CodeGuard",
        pull_number=42,
    )


def test_sqlite_adapter_implements_async_protocol(
    adapter: SQLiteWebhookJobQueueAdapter,
) -> None:
    assert isinstance(adapter, AsyncWebhookJobQueueProtocol)


async def test_enqueue_and_get_job(
    adapter: SQLiteWebhookJobQueueAdapter,
) -> None:
    job = await enqueue_test_job(adapter)

    assert job.delivery_id == "async-delivery-001"
    assert job.status == "queued"
    assert job.attempts == 0

    retrieved = await adapter.get_job(job.delivery_id)

    assert retrieved == job


async def test_get_job_returns_none_for_missing_delivery(
    adapter: SQLiteWebhookJobQueueAdapter,
) -> None:
    result = await adapter.get_job("missing-delivery")

    assert result is None


async def test_empty_queue_returns_zero_statistics(
    adapter: SQLiteWebhookJobQueueAdapter,
) -> None:
    stats = await adapter.get_queue_stats()

    assert stats.queued == 0
    assert stats.processing == 0
    assert stats.completed == 0
    assert stats.failed == 0
    assert stats.expired_processing == 0
    assert stats.total == 0


async def test_claim_renew_and_complete_job(
    adapter: SQLiteWebhookJobQueueAdapter,
) -> None:
    await enqueue_test_job(adapter)

    claimed = await adapter.claim_next_job(
        lease_seconds=60,
    )

    assert claimed is not None
    assert claimed.status == "processing"
    assert claimed.attempts == 1
    assert claimed.lease_expires_at is not None

    original_expiry = claimed.lease_expires_at

    await adapter.renew_job_lease(
        claimed.delivery_id,
        attempt=claimed.attempts,
        lease_seconds=300,
    )

    renewed = await adapter.get_job(claimed.delivery_id)

    assert renewed is not None
    assert renewed.lease_expires_at is not None
    assert renewed.lease_expires_at > original_expiry

    await adapter.complete_job(
        claimed.delivery_id,
        attempt=claimed.attempts,
    )

    completed = await adapter.get_job(claimed.delivery_id)

    assert completed is not None
    assert completed.status == "completed"
    assert completed.lease_expires_at is None


async def test_fail_job_schedules_retry_and_terminal_failure(
    adapter: SQLiteWebhookJobQueueAdapter,
) -> None:
    await enqueue_test_job(adapter)

    first_attempt = await adapter.claim_next_job()

    assert first_attempt is not None

    await adapter.fail_job(
        first_attempt.delivery_id,
        attempt=first_attempt.attempts,
        error="Temporary failure",
        retry_delay_seconds=0,
        max_attempts=2,
    )

    retry_job = await adapter.get_job(first_attempt.delivery_id)

    assert retry_job is not None
    assert retry_job.status == "queued"

    second_attempt = await adapter.claim_next_job()

    assert second_attempt is not None
    assert second_attempt.attempts == 2

    await adapter.fail_job(
        second_attempt.delivery_id,
        attempt=second_attempt.attempts,
        error="Permanent failure",
        retry_delay_seconds=0,
        max_attempts=2,
    )

    failed_job = await adapter.get_job(second_attempt.delivery_id)

    assert failed_job is not None
    assert failed_job.status == "failed"


async def test_duplicate_enqueue_is_idempotent(
    adapter: SQLiteWebhookJobQueueAdapter,
) -> None:
    first = await enqueue_test_job(adapter)

    second = await enqueue_test_job(adapter)

    assert first == second

    stats = await adapter.get_queue_stats()

    assert stats.total == 1
    assert stats.queued == 1


async def test_duplicate_delivery_with_different_data_is_rejected(
    adapter: SQLiteWebhookJobQueueAdapter,
) -> None:
    await enqueue_test_job(adapter)

    with pytest.raises(ValueError):
        await adapter.enqueue_job(
            delivery_id="async-delivery-001",
            event="pull_request",
            action="synchronize",
            owner="octocat",
            repo="CodeGuard",
            pull_number=42,
        )


async def test_cancellation_waits_for_in_flight_sqlite_operation(
    queue: WebhookJobQueue,
    adapter: SQLiteWebhookJobQueueAdapter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    original_enqueue = queue.enqueue_job

    def delayed_enqueue(
        *,
        delivery_id: str,
        event: str,
        action: str,
        owner: str,
        repo: str,
        pull_number: int,
    ) -> WebhookJob:
        started.set()

        if not release.wait(timeout=5):
            raise TimeoutError("SQLite operation was not released.")

        job = original_enqueue(
            delivery_id=delivery_id,
            event=event,
            action=action,
            owner=owner,
            repo=repo,
            pull_number=pull_number,
        )

        finished.set()
        return job

    monkeypatch.setattr(
        queue,
        "enqueue_job",
        delayed_enqueue,
    )

    task = asyncio.create_task(
        enqueue_test_job(
            adapter,
            delivery_id="cancelled-delivery-001",
        )
    )

    assert await asyncio.to_thread(started.wait, 2)

    task.cancel()

    await asyncio.sleep(0)

    release.set()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert finished.is_set()

    persisted = queue.get_job("cancelled-delivery-001")

    assert persisted is not None
    assert persisted.status == "queued"
