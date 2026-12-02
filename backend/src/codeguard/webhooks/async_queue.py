from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Protocol, TypeVar, runtime_checkable

from codeguard.webhooks.job_queue import (
    WebhookJob,
    WebhookJobQueueProtocol,
    WebhookQueueStats,
)

_ResultT = TypeVar("_ResultT")


@runtime_checkable
class AsyncWebhookJobQueueProtocol(Protocol):
    """Asynchronous contract for durable webhook job storage."""

    async def enqueue_job(
        self,
        *,
        delivery_id: str,
        event: str,
        action: str,
        owner: str,
        repo: str,
        pull_number: int,
    ) -> WebhookJob: ...

    async def get_job(
        self,
        delivery_id: str,
    ) -> WebhookJob | None: ...

    async def get_queue_stats(self) -> WebhookQueueStats: ...

    async def claim_next_job(
        self,
        *,
        lease_seconds: int = 300,
        max_attempts: int = 5,
    ) -> WebhookJob | None: ...

    async def renew_job_lease(
        self,
        delivery_id: str,
        *,
        attempt: int,
        lease_seconds: int = 300,
    ) -> None: ...

    async def complete_job(
        self,
        delivery_id: str,
        *,
        attempt: int,
    ) -> None: ...

    async def fail_job(
        self,
        delivery_id: str,
        *,
        attempt: int,
        error: str,
        retry_delay_seconds: int = 30,
        max_attempts: int = 5,
    ) -> None: ...


class SQLiteWebhookJobQueueAdapter:
    """Expose the synchronous SQLite queue through an async interface."""

    def __init__(
        self,
        queue: WebhookJobQueueProtocol,
    ) -> None:
        if not isinstance(queue, WebhookJobQueueProtocol):
            raise TypeError("queue must implement WebhookJobQueueProtocol.")

        self._queue = queue

    async def _run(
        self,
        operation: Callable[[], _ResultT],
    ) -> _ResultT:
        """Offload SQLite I/O and wait for an active thread on cancellation."""

        operation_task = asyncio.create_task(asyncio.to_thread(operation))

        try:
            return await asyncio.shield(operation_task)

        except asyncio.CancelledError as cancellation:
            try:
                await asyncio.shield(operation_task)
            except Exception as operation_error:
                raise cancellation from operation_error

            raise cancellation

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
        """Persist a webhook job without blocking the event loop."""

        return await self._run(
            lambda: self._queue.enqueue_job(
                delivery_id=delivery_id,
                event=event,
                action=action,
                owner=owner,
                repo=repo,
                pull_number=pull_number,
            )
        )

    async def get_job(
        self,
        delivery_id: str,
    ) -> WebhookJob | None:
        """Retrieve a persisted webhook job."""

        return await self._run(lambda: self._queue.get_job(delivery_id))

    async def get_queue_stats(self) -> WebhookQueueStats:
        """Return read-only webhook queue statistics."""

        return await self._run(self._queue.get_queue_stats)

    async def claim_next_job(
        self,
        *,
        lease_seconds: int = 300,
        max_attempts: int = 5,
    ) -> WebhookJob | None:
        """Atomically claim the next available job."""

        return await self._run(
            lambda: self._queue.claim_next_job(
                lease_seconds=lease_seconds,
                max_attempts=max_attempts,
            )
        )

    async def renew_job_lease(
        self,
        delivery_id: str,
        *,
        attempt: int,
        lease_seconds: int = 300,
    ) -> None:
        """Renew the lease for the current job attempt."""

        await self._run(
            lambda: self._queue.renew_job_lease(
                delivery_id,
                attempt=attempt,
                lease_seconds=lease_seconds,
            )
        )

    async def complete_job(
        self,
        delivery_id: str,
        *,
        attempt: int,
    ) -> None:
        """Complete the current processing attempt."""

        await self._run(
            lambda: self._queue.complete_job(
                delivery_id,
                attempt=attempt,
            )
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

        await self._run(
            lambda: self._queue.fail_job(
                delivery_id,
                attempt=attempt,
                error=error,
                retry_delay_seconds=retry_delay_seconds,
                max_attempts=max_attempts,
            )
        )
