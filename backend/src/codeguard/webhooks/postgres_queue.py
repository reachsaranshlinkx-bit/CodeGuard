from __future__ import annotations

from datetime import datetime
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from codeguard.db.models import WebhookJobRecord
from codeguard.db.repositories.webhook_job import (
    WebhookJobRepository,
)
from codeguard.webhooks.async_queue import AsyncWebhookJobQueueProtocol
from codeguard.webhooks.job_queue import (
    JobStatus,
    WebhookJob,
    WebhookQueueStats,
)


def _format_timestamp(value: datetime, field_name: str) -> str:
    """Convert a timezone-aware database timestamp to ISO 8601."""

    if value.tzinfo is None or value.utcoffset() is None:
        raise RuntimeError(
            f"Database field {field_name} must contain a timezone-aware timestamp."
        )

    return value.isoformat()


def _record_to_webhook_job(record: WebhookJobRecord) -> WebhookJob:
    """Convert a PostgreSQL record into the shared webhook job model."""

    if record.status not in {
        "queued",
        "processing",
        "completed",
        "failed",
    }:
        raise RuntimeError("PostgreSQL returned an invalid webhook job status.")

    return WebhookJob(
        delivery_id=record.delivery_id,
        event=record.event,
        action=record.action,
        owner=record.owner,
        repo=record.repo,
        pull_number=record.pull_number,
        status=cast(JobStatus, record.status),
        attempts=record.attempts,
        created_at=_format_timestamp(record.created_at, "created_at"),
        updated_at=_format_timestamp(record.updated_at, "updated_at"),
        available_at=_format_timestamp(record.available_at, "available_at"),
        lease_expires_at=(
            _format_timestamp(record.lease_expires_at, "lease_expires_at")
            if record.lease_expires_at is not None
            else None
        ),
        last_error=record.last_error,
    )


class PostgresWebhookJobQueueAdapter(AsyncWebhookJobQueueProtocol):
    """Expose PostgreSQL-backed webhook jobs through the async queue protocol.

    The adapter owns transaction boundaries. The underlying repository
    performs database operations but never commits transactions itself.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def enqueue_job(
        self,
        *,
        delivery_id: str,
        event: str,
        action: str,
        owner: str,
        repo: str,
        pull_number: int,
    ) -> WebhookJob:
        """Persist a webhook job and commit the transaction."""

        async with self._session_factory.begin() as session:
            record = await WebhookJobRepository(session).enqueue_job(
                delivery_id=delivery_id,
                event=event,
                action=action,
                owner=owner,
                repo=repo,
                pull_number=pull_number,
            )

            job = _record_to_webhook_job(record)

        return job

    async def get_job(
        self,
        delivery_id: str,
    ) -> WebhookJob | None:
        """Retrieve a job without modifying queue state."""

        async with self._session_factory() as session:
            record = await WebhookJobRepository(session).get_by_delivery_id(delivery_id)

            if record is None:
                return None

            return _record_to_webhook_job(record)

    async def get_queue_stats(self) -> WebhookQueueStats:
        """Return aggregate queue statistics."""

        async with self._session_factory() as session:
            counts = await WebhookJobRepository(session).get_queue_counts()

        return WebhookQueueStats(
            queued=counts.queued,
            processing=counts.processing,
            completed=counts.completed,
            failed=counts.failed,
            expired_processing=counts.expired_processing,
        )

    async def claim_next_job(
        self,
        *,
        lease_seconds: int = 300,
        max_attempts: int = 5,
    ) -> WebhookJob | None:
        """Atomically claim a job and commit the lease before returning it."""

        async with self._session_factory.begin() as session:
            record = await WebhookJobRepository(session).claim_next_job(
                lease_seconds=lease_seconds,
                max_attempts=max_attempts,
            )

            job = _record_to_webhook_job(record) if record is not None else None

        return job

    async def renew_job_lease(
        self,
        delivery_id: str,
        *,
        attempt: int,
        lease_seconds: int = 300,
    ) -> None:
        """Renew the current processing attempt."""

        async with self._session_factory.begin() as session:
            await WebhookJobRepository(session).renew_job_lease(
                delivery_id,
                attempt=attempt,
                lease_seconds=lease_seconds,
            )

    async def complete_job(
        self,
        delivery_id: str,
        *,
        attempt: int,
    ) -> None:
        """Mark the current processing attempt as completed."""

        async with self._session_factory.begin() as session:
            await WebhookJobRepository(session).complete_job(
                delivery_id,
                attempt=attempt,
            )

    async def fail_job(
        self,
        delivery_id: str,
        *,
        attempt: int,
        error: str,
        retry_delay_seconds: int = 30,
        max_attempts: int = 5,
    ) -> None:
        """Schedule a retry or permanently fail the current attempt."""

        async with self._session_factory.begin() as session:
            await WebhookJobRepository(session).fail_job(
                delivery_id,
                attempt=attempt,
                error=error,
                retry_delay_seconds=retry_delay_seconds,
                max_attempts=max_attempts,
            )
