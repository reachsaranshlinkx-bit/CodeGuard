from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from codeguard.db.models import WebhookJobRecord
from codeguard.db.repositories.webhook_job import WebhookJobRepository


async def _enqueue_job(
    session: AsyncSession,
    delivery_id: str | None = None,
) -> WebhookJobRecord:
    """Create a webhook job using the repository."""

    return await WebhookJobRepository(session).enqueue_job(
        delivery_id=delivery_id or f"test-{uuid4()}",
        event="pull_request",
        action="opened",
        owner="test-owner",
        repo="test-repo",
        pull_number=1,
    )


async def test_enqueue_job_creates_queued_job(
    postgres_session: AsyncSession,
) -> None:
    repository = WebhookJobRepository(postgres_session)
    delivery_id = f"test-{uuid4()}"

    job = await repository.enqueue_job(
        delivery_id=delivery_id,
        event="pull_request",
        action="opened",
        owner="test-owner",
        repo="test-repo",
        pull_number=1,
    )

    assert job.delivery_id == delivery_id
    assert job.event == "pull_request"
    assert job.action == "opened"
    assert job.owner == "test-owner"
    assert job.repo == "test-repo"
    assert job.pull_number == 1
    assert job.status == "queued"
    assert job.attempts == 0
    assert job.lease_expires_at is None
    assert job.last_error is None
    assert job.created_at is not None
    assert job.updated_at is not None


async def test_enqueue_job_is_idempotent(
    postgres_session: AsyncSession,
) -> None:
    repository = WebhookJobRepository(postgres_session)
    delivery_id = f"test-{uuid4()}"

    first = await _enqueue_job(postgres_session, delivery_id)
    second = await repository.enqueue_job(
        delivery_id=delivery_id,
        event="pull_request",
        action="opened",
        owner="test-owner",
        repo="test-repo",
        pull_number=1,
    )

    assert first.id == second.id
    assert first.delivery_id == second.delivery_id


async def test_enqueue_job_rejects_conflicting_payload(
    postgres_session: AsyncSession,
) -> None:
    delivery_id = f"test-{uuid4()}"

    await _enqueue_job(postgres_session, delivery_id)

    with pytest.raises(ValueError, match="different job data"):
        await WebhookJobRepository(postgres_session).enqueue_job(
            delivery_id=delivery_id,
            event="pull_request",
            action="closed",
            owner="test-owner",
            repo="test-repo",
            pull_number=1,
        )


async def test_get_by_delivery_id_returns_job_or_none(
    postgres_session: AsyncSession,
) -> None:
    repository = WebhookJobRepository(postgres_session)
    job = await _enqueue_job(postgres_session)

    retrieved = await repository.get_by_delivery_id(job.delivery_id)
    missing = await repository.get_by_delivery_id(f"missing-{uuid4()}")

    assert retrieved is not None
    assert retrieved.id == job.id
    assert missing is None


async def test_claim_next_job_claims_oldest_eligible_job(
    postgres_session: AsyncSession,
) -> None:
    repository = WebhookJobRepository(postgres_session)

    first = await _enqueue_job(postgres_session)
    second = await _enqueue_job(postgres_session)

    # Make ordering deterministic instead of relying on timestamp precision.
    first.created_at = datetime(2000, 1, 1, tzinfo=UTC)
    second.created_at = datetime(2001, 1, 1, tzinfo=UTC)

    await postgres_session.flush()

    claimed = await repository.claim_next_job(lease_seconds=120)

    assert claimed is not None
    assert claimed.id == first.id
    assert claimed.delivery_id == first.delivery_id
    assert claimed.status == "processing"
    assert claimed.attempts == 1
    assert claimed.lease_expires_at is not None
    assert claimed.last_error is None


async def test_repository_renews_and_completes_current_lease(
    postgres_session: AsyncSession,
) -> None:
    repository = WebhookJobRepository(postgres_session)

    job = await _enqueue_job(postgres_session)
    claimed = await repository.claim_next_job(lease_seconds=60)

    assert claimed is not None
    assert claimed.delivery_id == job.delivery_id
    assert claimed.lease_expires_at is not None

    original_expiry = claimed.lease_expires_at

    await repository.renew_job_lease(
        job.delivery_id,
        attempt=claimed.attempts,
        lease_seconds=600,
    )

    await postgres_session.refresh(job)

    assert job.lease_expires_at is not None
    assert job.lease_expires_at > original_expiry

    await repository.complete_job(
        job.delivery_id,
        attempt=claimed.attempts,
    )

    await postgres_session.refresh(job)

    assert job.status == "completed"
    assert job.lease_expires_at is None
    assert job.last_error is None


async def test_fail_job_requeues_with_retry_delay(
    postgres_session: AsyncSession,
) -> None:
    repository = WebhookJobRepository(postgres_session)
    job = await _enqueue_job(postgres_session)

    claimed = await repository.claim_next_job()

    assert claimed is not None

    before_failure = datetime.now(UTC)

    await repository.fail_job(
        job.delivery_id,
        attempt=claimed.attempts,
        error="  Temporary GitHub API failure  ",
        retry_delay_seconds=120,
        max_attempts=5,
    )

    await postgres_session.refresh(job)

    assert job.status == "queued"
    assert job.lease_expires_at is None
    assert job.last_error == "Temporary GitHub API failure"
    assert job.available_at is not None
    assert job.available_at >= before_failure + timedelta(seconds=110)


async def test_expired_attempt_cannot_be_used_by_stale_worker(
    postgres_session: AsyncSession,
) -> None:
    repository = WebhookJobRepository(postgres_session)
    job = await _enqueue_job(postgres_session)

    first_claim = await repository.claim_next_job()

    assert first_claim is not None
    assert first_claim.attempts == 1

    # Simulate the first worker losing its lease.
    first_claim.lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)
    await postgres_session.flush()

    # A second worker reclaims the same job.
    second_claim = await repository.claim_next_job()

    assert second_claim is not None
    assert second_claim.id == job.id
    assert second_claim.attempts == 2

    # The old attempt must no longer be allowed to modify the job.
    with pytest.raises(ValueError, match="attempt is no longer current"):
        await repository.renew_job_lease(
            job.delivery_id,
            attempt=1,
        )

    with pytest.raises(ValueError, match="attempt is no longer current"):
        await repository.complete_job(
            job.delivery_id,
            attempt=1,
        )

    with pytest.raises(ValueError, match="attempt is no longer current"):
        await repository.fail_job(
            job.delivery_id,
            attempt=1,
            error="Stale worker error",
        )

    await postgres_session.refresh(job)

    assert job.status == "processing"
    assert job.attempts == 2


async def test_claim_marks_exhausted_expired_job_as_failed(
    postgres_session: AsyncSession,
) -> None:
    repository = WebhookJobRepository(postgres_session)
    job = await _enqueue_job(postgres_session)

    claimed = await repository.claim_next_job(max_attempts=1)

    assert claimed is not None
    assert claimed.attempts == 1

    claimed.lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)
    await postgres_session.flush()

    next_job = await repository.claim_next_job(max_attempts=1)

    await postgres_session.refresh(job)

    assert next_job is None
    assert job.status == "failed"
    assert job.lease_expires_at is None
    assert job.last_error == "Maximum attempts exceeded before recovery."


async def test_get_queue_counts_reports_all_job_states(
    postgres_session: AsyncSession,
) -> None:
    repository = WebhookJobRepository(postgres_session)

    # Keep one queued job unavailable so other jobs can be claimed.
    queued_job = await _enqueue_job(postgres_session)
    queued_job.available_at = datetime(2099, 1, 1, tzinfo=UTC)
    await postgres_session.flush()

    # Leave one job actively processing.
    processing_job = await _enqueue_job(postgres_session)
    processing_claim = await repository.claim_next_job()

    assert processing_claim is not None
    assert processing_claim.id == processing_job.id

    # Complete one job.
    completed_job = await _enqueue_job(postgres_session)
    completed_claim = await repository.claim_next_job()

    assert completed_claim is not None
    assert completed_claim.id == completed_job.id

    await repository.complete_job(
        completed_job.delivery_id,
        attempt=completed_claim.attempts,
    )

    # Permanently fail another job.
    failed_job = await _enqueue_job(postgres_session)
    failed_claim = await repository.claim_next_job(max_attempts=1)

    assert failed_claim is not None
    assert failed_claim.id == failed_job.id

    await repository.fail_job(
        failed_job.delivery_id,
        attempt=failed_claim.attempts,
        error="Permanent failure",
        max_attempts=1,
    )

    # Create an expired processing lease.
    expired_job = await _enqueue_job(postgres_session)
    expired_claim = await repository.claim_next_job()

    assert expired_claim is not None
    assert expired_claim.id == expired_job.id

    expired_claim.lease_expires_at = datetime(2000, 1, 1, tzinfo=UTC)
    await postgres_session.flush()

    counts = await repository.get_queue_counts()

    assert counts.queued == 1
    assert counts.processing == 2
    assert counts.completed == 1
    assert counts.failed == 1
    assert counts.expired_processing == 1


async def test_repository_allows_only_one_concurrent_claim(
    postgres_engine: AsyncEngine,
) -> None:
    """Two workers must not claim the same persisted job."""

    session_factory = async_sessionmaker(
        postgres_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    delivery_id = f"concurrent-{uuid4()}"
    start_barrier = asyncio.Barrier(2)

    try:
        async with session_factory.begin() as setup_session:
            await _enqueue_job(setup_session, delivery_id)

        async def attempt_claim() -> tuple[int, str | None]:
            async with session_factory.begin() as session:
                backend_pid = await session.scalar(text("SELECT pg_backend_pid()"))
                assert isinstance(backend_pid, int)

                await start_barrier.wait()

                job = await WebhookJobRepository(session).claim_next_job()

                return (
                    backend_pid,
                    job.delivery_id if job is not None else None,
                )

        results = await asyncio.wait_for(
            asyncio.gather(
                attempt_claim(),
                attempt_claim(),
            ),
            timeout=15,
        )

        backend_pids = [result[0] for result in results]
        claimed_delivery_ids = [
            result[1] for result in results if result[1] is not None
        ]

        # Confirm the workers used independent PostgreSQL connections.
        assert len(set(backend_pids)) == 2

        # Exactly one worker should successfully claim the single job.
        assert claimed_delivery_ids == [delivery_id]

    finally:
        async with session_factory.begin() as cleanup_session:
            await cleanup_session.execute(
                delete(WebhookJobRecord).where(
                    WebhookJobRecord.delivery_id == delivery_id
                )
            )
