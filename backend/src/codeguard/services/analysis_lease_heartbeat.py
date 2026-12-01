import asyncio
import logging
import math
from collections.abc import Awaitable
from typing import TypeVar
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from codeguard.db.repositories.analysis import AnalysisRepository

logger = logging.getLogger(__name__)

T = TypeVar("T")


class AnalysisLeaseLostError(RuntimeError):
    """Raised when an analysis can no longer prove ownership of its lease."""


class AnalysisLeaseHeartbeat:
    """Renew a PostgreSQL analysis lease while an async operation is running."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        analysis_id: UUID,
        lease_token: UUID,
        lease_seconds: int,
        renewal_interval_seconds: float | None = None,
    ) -> None:
        if not isinstance(analysis_id, UUID):
            raise ValueError("analysis_id must be a UUID.")

        if not isinstance(lease_token, UUID):
            raise ValueError("lease_token must be a UUID.")

        if (
            isinstance(lease_seconds, bool)
            or not isinstance(lease_seconds, int)
            or lease_seconds <= 0
        ):
            raise ValueError("lease_seconds must be a positive integer.")

        interval = (
            lease_seconds / 3
            if renewal_interval_seconds is None
            else renewal_interval_seconds
        )

        if isinstance(interval, bool) or not isinstance(interval, (int, float)):
            raise ValueError("renewal_interval_seconds must be a positive number.")

        try:
            interval_is_finite = math.isfinite(interval)
        except OverflowError:
            interval_is_finite = False

        if not interval_is_finite or interval <= 0 or interval >= lease_seconds:
            raise ValueError(
                "renewal_interval_seconds must be finite, positive, "
                "and shorter than lease_seconds."
            )

        self._session_factory = session_factory
        self._analysis_id = analysis_id
        self._lease_token = lease_token
        self._lease_seconds = lease_seconds
        self._renewal_interval_seconds = float(interval)

        self._stop_event = asyncio.Event()
        self._lease_lost_event = asyncio.Event()
        self._failure: Exception | None = None
        self._started = False

    async def run(self, operation: Awaitable[T]) -> T:
        """Run an operation while renewing its lease.

        The operation is cancelled if lease ownership is lost or renewal fails.
        The heartbeat is always stopped and awaited before this method returns.
        """

        if self._started:
            raise RuntimeError("An AnalysisLeaseHeartbeat can only run once.")

        self._started = True

        operation_task = asyncio.create_task(self._await_operation(operation))
        heartbeat_task = asyncio.create_task(self._maintain_lease())
        lease_lost_task = asyncio.create_task(self._lease_lost_event.wait())

        try:
            await asyncio.wait(
                {operation_task, lease_lost_task},
                return_when=asyncio.FIRST_COMPLETED,
            )

            if self._lease_lost_event.is_set():
                operation_task.cancel()
                await asyncio.gather(operation_task, return_exceptions=True)
                self._raise_lease_lost()

            result = await operation_task

        finally:
            self._stop_event.set()

            if not operation_task.done():
                operation_task.cancel()

            if not lease_lost_task.done():
                lease_lost_task.cancel()

            await asyncio.gather(
                operation_task,
                heartbeat_task,
                lease_lost_task,
                return_exceptions=True,
            )

        # A renewal may have finished at almost the same time as the operation.
        # Check again before allowing the caller to persist the analysis.
        if self._lease_lost_event.is_set():
            self._raise_lease_lost()

        return result

    async def _await_operation(self, operation: Awaitable[T]) -> T:
        return await operation

    async def _maintain_lease(self) -> None:
        """Renew the lease using a fresh, short-lived database session."""

        try:
            while not self._stop_event.is_set():
                try:
                    await asyncio.wait_for(
                        self._stop_event.wait(),
                        timeout=self._renewal_interval_seconds,
                    )
                    return
                except TimeoutError:
                    pass

                if self._stop_event.is_set():
                    return

                async with self._session_factory() as session:
                    async with session.begin():
                        renewed = await AnalysisRepository(session).renew_lease(
                            self._analysis_id,
                            lease_token=self._lease_token,
                            lease_seconds=self._lease_seconds,
                        )

                if renewed is None:
                    self._lease_lost_event.set()
                    logger.warning(
                        "Analysis %s no longer owns its execution lease.",
                        self._analysis_id,
                    )
                    return

        except asyncio.CancelledError:
            raise
        except Exception as error:
            self._failure = error
            self._lease_lost_event.set()
            logger.exception(
                "Failed to renew the execution lease for analysis %s.",
                self._analysis_id,
            )

    def _raise_lease_lost(self) -> None:
        error = AnalysisLeaseLostError(
            f"Analysis {self._analysis_id} lost its execution lease. "
            "The analysis operation was cancelled."
        )

        if self._failure is not None:
            raise error from self._failure

        raise error
