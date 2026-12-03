from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from codeguard.db.models import WebhookJobRecord


@dataclass(frozen=True, slots=True)
class WebhookJobCounts:
    """Aggregate counts for persisted webhook jobs."""

    queued: int
    processing: int
    completed: int
    failed: int
    expired_processing: int


class WebhookJobRepository:
    """Provide asynchronous persistence operations for webhook jobs.

    This repository does not own transaction boundaries.
    The caller is responsible for committing or rolling back.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _validate_delivery_id(delivery_id: str) -> None:
        """Validate the persisted webhook delivery identifier."""

        if not isinstance(delivery_id, str):
            raise TypeError("delivery_id must be a string.")

        if not delivery_id.strip():
            raise ValueError("delivery_id must not be empty.")

        if len(delivery_id) > 255:
            raise ValueError("delivery_id must not exceed 255 characters.")

    @staticmethod
    def _validate_required_text(value: str, field_name: str) -> None:
        """Validate a required non-empty string."""

        if not isinstance(value, str):
            raise TypeError(f"{field_name} must be a string.")

        if not value.strip():
            raise ValueError(f"{field_name} must not be empty.")

    @staticmethod
    def _validate_positive_integer(value: int, field_name: str) -> None:
        """Reject booleans and non-positive integer values."""

        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{field_name} must be a positive integer.")

    @staticmethod
    def _validate_non_negative_integer(
        value: int,
        field_name: str,
    ) -> None:
        """Reject booleans and negative integer values."""

        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{field_name} must be a non-negative integer.")

    async def _database_now(self) -> datetime:
        """Get the current timezone-aware timestamp from PostgreSQL."""

        value = await self._session.scalar(select(func.clock_timestamp()))

        if not isinstance(value, datetime) or value.tzinfo is None:
            raise RuntimeError("PostgreSQL did not return a timezone-aware timestamp.")

        return value

    async def get_by_delivery_id(
        self,
        delivery_id: str,
    ) -> WebhookJobRecord | None:
        """Retrieve a persisted job by its GitHub delivery ID."""

        self._validate_delivery_id(delivery_id)

        statement = select(WebhookJobRecord).where(
            WebhookJobRecord.delivery_id == delivery_id
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def enqueue_job(
        self,
        *,
        delivery_id: str,
        event: str,
        action: str,
        owner: str,
        repo: str,
        pull_number: int,
    ) -> WebhookJobRecord:
        """Insert a job idempotently and reject conflicting delivery data."""

        self._validate_delivery_id(delivery_id)
        self._validate_required_text(event, "event")
        self._validate_required_text(action, "action")
        self._validate_required_text(owner, "owner")
        self._validate_required_text(repo, "repo")
        self._validate_positive_integer(pull_number, "pull_number")

        incoming_data = (
            event,
            action,
            owner,
            repo,
            pull_number,
        )

        statement = (
            insert(WebhookJobRecord)
            .values(
                delivery_id=delivery_id,
                event=event,
                action=action,
                owner=owner,
                repo=repo,
                pull_number=pull_number,
            )
            .on_conflict_do_nothing(index_elements=[WebhookJobRecord.delivery_id])
            .returning(WebhookJobRecord)
        )

        result = await self._session.execute(statement)
        created_job = result.scalar_one_or_none()

        if created_job is not None:
            return created_job

        existing_job = await self.get_by_delivery_id(delivery_id)

        if existing_job is None:
            raise RuntimeError(
                "Webhook job conflicted during insertion but could not be retrieved."
            )

        existing_data = (
            existing_job.event,
            existing_job.action,
            existing_job.owner,
            existing_job.repo,
            existing_job.pull_number,
        )

        if existing_data != incoming_data:
            raise ValueError("Delivery ID was reused with different job data.")

        return existing_job

    async def get_queue_counts(self) -> WebhookJobCounts:
        """Return read-only queue statistics."""

        now = await self._database_now()

        statement = select(
            func.count().filter(WebhookJobRecord.status == "queued").label("queued"),
            func.count()
            .filter(WebhookJobRecord.status == "processing")
            .label("processing"),
            func.count()
            .filter(WebhookJobRecord.status == "completed")
            .label("completed"),
            func.count().filter(WebhookJobRecord.status == "failed").label("failed"),
            func.count()
            .filter(
                and_(
                    WebhookJobRecord.status == "processing",
                    WebhookJobRecord.lease_expires_at.is_not(None),
                    WebhookJobRecord.lease_expires_at <= now,
                )
            )
            .label("expired_processing"),
        )

        result = await self._session.execute(statement)
        row = result.one()

        return WebhookJobCounts(
            queued=int(row.queued),
            processing=int(row.processing),
            completed=int(row.completed),
            failed=int(row.failed),
            expired_processing=int(row.expired_processing),
        )

    async def claim_next_job(
        self,
        *,
        lease_seconds: int = 300,
        max_attempts: int = 5,
    ) -> WebhookJobRecord | None:
        """Atomically claim the oldest available job.

        FOR UPDATE SKIP LOCKED allows competing workers to claim
        different jobs without waiting on one another.
        """

        self._validate_positive_integer(lease_seconds, "lease_seconds")
        self._validate_positive_integer(max_attempts, "max_attempts")

        now = await self._database_now()

        # Permanently fail jobs that have exhausted their attempts
        # and are ready for recovery.
        exhausted_statement = (
            update(WebhookJobRecord)
            .where(
                WebhookJobRecord.attempts >= max_attempts,
                or_(
                    and_(
                        WebhookJobRecord.status == "queued",
                        WebhookJobRecord.available_at <= now,
                    ),
                    and_(
                        WebhookJobRecord.status == "processing",
                        WebhookJobRecord.lease_expires_at.is_not(None),
                        WebhookJobRecord.lease_expires_at <= now,
                    ),
                ),
            )
            .values(
                status="failed",
                updated_at=now,
                lease_expires_at=None,
                last_error=("Maximum attempts exceeded before recovery."),
            )
            .execution_options(synchronize_session=False)
        )

        await self._session.execute(exhausted_statement)

        # Select and lock one eligible job.
        eligible_statement = (
            select(WebhookJobRecord)
            .where(
                WebhookJobRecord.attempts < max_attempts,
                or_(
                    and_(
                        WebhookJobRecord.status == "queued",
                        WebhookJobRecord.available_at <= now,
                    ),
                    and_(
                        WebhookJobRecord.status == "processing",
                        WebhookJobRecord.lease_expires_at.is_not(None),
                        WebhookJobRecord.lease_expires_at <= now,
                    ),
                ),
            )
            .order_by(
                WebhookJobRecord.created_at.asc(),
                WebhookJobRecord.delivery_id.asc(),
            )
            .limit(1)
            .with_for_update(skip_locked=True)
        )

        result = await self._session.execute(eligible_statement)
        job = result.scalar_one_or_none()

        if job is None:
            return None

        # Calculate the lease from the database clock after acquiring
        # the row lock.
        claimed_at = await self._database_now()

        job.status = "processing"
        job.attempts += 1
        job.updated_at = claimed_at
        job.lease_expires_at = claimed_at + timedelta(seconds=lease_seconds)
        job.last_error = None

        await self._session.flush()

        return job

    async def renew_job_lease(
        self,
        delivery_id: str,
        *,
        attempt: int,
        lease_seconds: int = 300,
    ) -> None:
        """Renew only the current, unexpired processing attempt."""

        self._validate_delivery_id(delivery_id)
        self._validate_positive_integer(attempt, "attempt")
        self._validate_positive_integer(lease_seconds, "lease_seconds")

        now = await self._database_now()

        statement = (
            update(WebhookJobRecord)
            .where(
                WebhookJobRecord.delivery_id == delivery_id,
                WebhookJobRecord.status == "processing",
                WebhookJobRecord.attempts == attempt,
                WebhookJobRecord.lease_expires_at.is_not(None),
                WebhookJobRecord.lease_expires_at > now,
            )
            .values(
                updated_at=now,
                lease_expires_at=(now + timedelta(seconds=lease_seconds)),
            )
            .returning(WebhookJobRecord.delivery_id)
        )

        result = await self._session.execute(statement)

        if result.scalar_one_or_none() is None:
            raise ValueError(
                "Job does not exist, is not processing, "
                "or this attempt is no longer current."
            )

    async def complete_job(
        self,
        delivery_id: str,
        *,
        attempt: int,
    ) -> None:
        """Complete only the current, unexpired processing attempt."""

        self._validate_delivery_id(delivery_id)
        self._validate_positive_integer(attempt, "attempt")

        now = await self._database_now()

        statement = (
            update(WebhookJobRecord)
            .where(
                WebhookJobRecord.delivery_id == delivery_id,
                WebhookJobRecord.status == "processing",
                WebhookJobRecord.attempts == attempt,
                WebhookJobRecord.lease_expires_at.is_not(None),
                WebhookJobRecord.lease_expires_at > now,
            )
            .values(
                status="completed",
                updated_at=now,
                lease_expires_at=None,
                last_error=None,
            )
            .returning(WebhookJobRecord.delivery_id)
        )

        result = await self._session.execute(statement)

        if result.scalar_one_or_none() is None:
            raise ValueError(
                "Job does not exist, is not processing, "
                "or this attempt is no longer current."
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

        self._validate_delivery_id(delivery_id)
        self._validate_positive_integer(attempt, "attempt")
        self._validate_non_negative_integer(
            retry_delay_seconds,
            "retry_delay_seconds",
        )
        self._validate_positive_integer(max_attempts, "max_attempts")

        if not isinstance(error, str):
            raise TypeError("error must be a string.")

        safe_error = error.strip()[:1000] or "Unknown error"

        now = await self._database_now()

        should_retry = attempt < max_attempts

        new_status = "queued" if should_retry else "failed"

        available_at = (
            now + timedelta(seconds=retry_delay_seconds) if should_retry else now
        )

        statement = (
            update(WebhookJobRecord)
            .where(
                WebhookJobRecord.delivery_id == delivery_id,
                WebhookJobRecord.status == "processing",
                WebhookJobRecord.attempts == attempt,
                WebhookJobRecord.lease_expires_at.is_not(None),
                WebhookJobRecord.lease_expires_at > now,
            )
            .values(
                status=new_status,
                updated_at=now,
                available_at=available_at,
                lease_expires_at=None,
                last_error=safe_error,
            )
            .returning(WebhookJobRecord.delivery_id)
        )

        result = await self._session.execute(statement)

        if result.scalar_one_or_none() is None:
            raise ValueError(
                "Job does not exist, is not processing, "
                "or this attempt is no longer current."
            )
