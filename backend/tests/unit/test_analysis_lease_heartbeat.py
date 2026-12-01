from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

import codeguard.services.analysis_lease_heartbeat as heartbeat_module
from codeguard.services.analysis_lease_heartbeat import (
    AnalysisLeaseHeartbeat,
    AnalysisLeaseLostError,
)


class FakeTransaction:
    async def __aenter__(self) -> FakeTransaction:
        return self

    async def __aexit__(
        self,
        exc_type: object,
        exc: object,
        traceback: object,
    ) -> bool:
        return False


class FakeSession:
    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(
        self,
        exc_type: object,
        exc: object,
        traceback: object,
    ) -> bool:
        return False

    def begin(self) -> FakeTransaction:
        return FakeTransaction()


class FakeSessionFactory:
    def __call__(self) -> FakeSession:
        return FakeSession()


def build_heartbeat(
    monkeypatch: pytest.MonkeyPatch,
    renew_lease: AsyncMock,
    *,
    interval: float = 0.01,
) -> tuple[AnalysisLeaseHeartbeat, SimpleNamespace, UUID, UUID]:
    analysis_id = uuid4()
    lease_token = uuid4()

    repository = SimpleNamespace(renew_lease=renew_lease)

    monkeypatch.setattr(
        heartbeat_module,
        "AnalysisRepository",
        lambda _session: repository,
    )

    heartbeat = AnalysisLeaseHeartbeat(
        session_factory=FakeSessionFactory(),
        analysis_id=analysis_id,
        lease_token=lease_token,
        lease_seconds=30,
        renewal_interval_seconds=interval,
    )

    return heartbeat, repository, analysis_id, lease_token


async def test_heartbeat_renews_lease_until_operation_finishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    renewed_twice = asyncio.Event()
    renewal_count = 0

    async def renew(
        _analysis_id: UUID,
        *,
        lease_token: UUID,
        lease_seconds: int,
    ) -> object:
        nonlocal renewal_count
        renewal_count += 1

        assert isinstance(lease_token, UUID)
        assert lease_seconds == 30

        if renewal_count >= 2:
            renewed_twice.set()

        return object()

    heartbeat, repository, analysis_id, lease_token = build_heartbeat(
        monkeypatch,
        AsyncMock(side_effect=renew),
    )

    async def operation() -> str:
        await asyncio.wait_for(renewed_twice.wait(), timeout=1)
        return "completed"

    result = await heartbeat.run(operation())

    assert result == "completed"
    assert repository.renew_lease.await_count >= 2
    repository.renew_lease.assert_awaited_with(
        analysis_id,
        lease_token=lease_token,
        lease_seconds=30,
    )


async def test_fast_operation_does_not_need_a_renewal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    heartbeat, repository, _, _ = build_heartbeat(
        monkeypatch,
        AsyncMock(return_value=object()),
    )

    async def operation() -> str:
        return "completed"

    result = await heartbeat.run(operation())

    assert result == "completed"
    repository.renew_lease.assert_not_awaited()


async def test_lost_lease_cancels_the_operation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    heartbeat, repository, _, _ = build_heartbeat(
        monkeypatch,
        AsyncMock(return_value=None),
    )

    operation_started = asyncio.Event()
    operation_cancelled = asyncio.Event()

    async def operation() -> None:
        operation_started.set()

        try:
            await asyncio.Event().wait()
        finally:
            operation_cancelled.set()

    task = asyncio.create_task(heartbeat.run(operation()))

    await asyncio.wait_for(operation_started.wait(), timeout=1)

    with pytest.raises(AnalysisLeaseLostError):
        await asyncio.wait_for(task, timeout=1)

    assert operation_cancelled.is_set()
    repository.renew_lease.assert_awaited_once()


async def test_database_error_cancels_the_operation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    heartbeat, repository, _, _ = build_heartbeat(
        monkeypatch,
        AsyncMock(side_effect=OSError("database unavailable")),
    )

    operation_started = asyncio.Event()
    operation_cancelled = asyncio.Event()

    async def operation() -> None:
        operation_started.set()

        try:
            await asyncio.Event().wait()
        finally:
            operation_cancelled.set()

    task = asyncio.create_task(heartbeat.run(operation()))

    await asyncio.wait_for(operation_started.wait(), timeout=1)

    with pytest.raises(AnalysisLeaseLostError) as exc_info:
        await asyncio.wait_for(task, timeout=1)

    assert isinstance(exc_info.value.__cause__, OSError)
    assert operation_cancelled.is_set()
    repository.renew_lease.assert_awaited_once()


async def test_caller_cancellation_stops_background_tasks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    heartbeat, repository, _, _ = build_heartbeat(
        monkeypatch,
        AsyncMock(return_value=object()),
        interval=5,
    )

    operation_started = asyncio.Event()
    operation_cancelled = asyncio.Event()

    async def operation() -> None:
        operation_started.set()

        try:
            await asyncio.Event().wait()
        finally:
            operation_cancelled.set()

    task = asyncio.create_task(heartbeat.run(operation()))

    await asyncio.wait_for(operation_started.wait(), timeout=1)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert operation_cancelled.is_set()
    repository.renew_lease.assert_not_awaited()
