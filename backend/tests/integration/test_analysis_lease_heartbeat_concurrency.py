import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, text, update
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from codeguard.db.database import create_session_factory
from codeguard.db.models import Analysis, PullRequest, Repository
from codeguard.db.repositories.analysis import AnalysisRepository
from codeguard.db.repositories.pull_request import PullRequestRepository
from codeguard.db.repositories.repository import RepositoryRepository
from codeguard.services.analysis_lease_heartbeat import (
    AnalysisLeaseHeartbeat,
    AnalysisLeaseLostError,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
async def engine_backed_session_factory(
    postgres_engine: AsyncEngine,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Use the PostgreSQL engine pool for independent connections."""

    yield create_session_factory(postgres_engine)


async def _create_claimed_analysis(
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[UUID, UUID, UUID, UUID, datetime]:
    """Create and commit a uniquely identified running analysis."""

    suffix = uuid4().hex[:12]

    async with session_factory.begin() as session:
        repository = await RepositoryRepository(session).create(
            github_repository_id=uuid4().int % 2_000_000_000 + 1,
            owner_login=f"heartbeat-{suffix}",
            name=f"lease-{suffix}",
            private=False,
            html_url=f"https://github.com/heartbeat-{suffix}/lease-{suffix}",
        )

        pull_request = await PullRequestRepository(session).create(
            repository_id=repository.id,
            number=uuid4().int % 2_000_000_000 + 1,
            title="Heartbeat concurrency integration test",
            html_url=(f"https://github.com/heartbeat-{suffix}/lease-{suffix}/pull/1"),
            state="open",
            head_ref="feature/heartbeat-test",
            head_sha="a" * 40,
            base_ref="main",
            base_sha="b" * 40,
        )

        analysis = await AnalysisRepository(session).create(
            pull_request_id=pull_request.id,
            head_sha="a" * 40,
            base_sha="b" * 40,
            repository_owner_login=f"heartbeat-{suffix}",
            repository_name=f"lease-{suffix}",
            pull_request_title="Heartbeat concurrency integration test",
            pull_request_html_url=pull_request.html_url,
        )

        lease_token = uuid4()

        claimed = await AnalysisRepository(session).claim_for_execution(
            analysis.id,
            lease_token=lease_token,
            lease_seconds=3,
        )

        assert claimed is not None
        assert claimed.lease_expires_at is not None

        return (
            repository.id,
            pull_request.id,
            analysis.id,
            lease_token,
            claimed.lease_expires_at,
        )


async def _cleanup_test_records(
    session_factory: async_sessionmaker[AsyncSession],
    repository_id: UUID,
    pull_request_id: UUID,
    analysis_id: UUID,
) -> None:
    """Delete only the records created by this test."""

    async with session_factory.begin() as session:
        await session.execute(delete(Analysis).where(Analysis.id == analysis_id))

        await session.execute(
            delete(PullRequest).where(PullRequest.id == pull_request_id)
        )

        await session.execute(delete(Repository).where(Repository.id == repository_id))


async def test_heartbeat_renews_lease_on_independent_connection(
    engine_backed_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Renew the lease on a connection separate from the analyzer."""

    session_factory = engine_backed_session_factory

    (
        repository_id,
        pull_request_id,
        analysis_id,
        lease_token,
        original_expiry,
    ) = await _create_claimed_analysis(session_factory)

    renewal_observed = asyncio.Event()
    heartbeat_backend_pids: list[int] = []
    operation_backend_pid: int | None = None

    original_renew_lease = AnalysisRepository.renew_lease

    async def tracked_renew_lease(
        repository: AnalysisRepository,
        record_id: UUID,
        *,
        lease_token: UUID,
        lease_seconds: int,
    ) -> Analysis | None:
        backend_pid = await repository._session.scalar(text("SELECT pg_backend_pid()"))

        assert isinstance(backend_pid, int)
        heartbeat_backend_pids.append(backend_pid)

        renewed = await original_renew_lease(
            repository,
            record_id,
            lease_token=lease_token,
            lease_seconds=lease_seconds,
        )

        if renewed is not None:
            renewal_observed.set()

        return renewed

    monkeypatch.setattr(
        AnalysisRepository,
        "renew_lease",
        tracked_renew_lease,
    )

    async def analyzer_operation() -> str:
        nonlocal operation_backend_pid

        # Keep the analyzer's connection checked out while the heartbeat runs.
        async with session_factory() as session:
            operation_backend_pid = await session.scalar(
                text("SELECT pg_backend_pid()")
            )

            assert isinstance(operation_backend_pid, int)

            await asyncio.wait_for(
                renewal_observed.wait(),
                timeout=5,
            )

            return "analysis completed"

    try:
        heartbeat = AnalysisLeaseHeartbeat(
            session_factory=session_factory,
            analysis_id=analysis_id,
            lease_token=lease_token,
            lease_seconds=3,
            renewal_interval_seconds=0.1,
        )

        result = await heartbeat.run(analyzer_operation())

        assert result == "analysis completed"
        assert operation_backend_pid is not None
        assert heartbeat_backend_pids

        # The analyzer and heartbeat must use different PostgreSQL connections.
        assert all(pid != operation_backend_pid for pid in heartbeat_backend_pids)

        async with session_factory() as session:
            persisted = await session.get(Analysis, analysis_id)

            assert persisted is not None
            assert persisted.status == "running"
            assert persisted.lease_token == lease_token
            assert persisted.lease_expires_at is not None
            assert persisted.lease_expires_at > original_expiry

    finally:
        await _cleanup_test_records(
            session_factory,
            repository_id,
            pull_request_id,
            analysis_id,
        )


async def test_heartbeat_detects_replaced_lease_on_independent_connection(
    engine_backed_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancel a stale analyzer when another connection replaces its lease."""

    session_factory = engine_backed_session_factory

    (
        repository_id,
        pull_request_id,
        analysis_id,
        lease_token,
        _,
    ) = await _create_claimed_analysis(session_factory)

    replacement_token = uuid4()
    replacement_expiry = datetime.now(UTC) + timedelta(minutes=5)

    operation_backend_pid: int | None = None
    replacement_backend_pid: int | None = None
    heartbeat_backend_pids: list[int] = []
    cancellation_observed = asyncio.Event()

    original_renew_lease = AnalysisRepository.renew_lease

    async def tracked_renew_lease(
        repository: AnalysisRepository,
        record_id: UUID,
        *,
        lease_token: UUID,
        lease_seconds: int,
    ) -> Analysis | None:
        backend_pid = await repository._session.scalar(text("SELECT pg_backend_pid()"))

        assert isinstance(backend_pid, int)
        heartbeat_backend_pids.append(backend_pid)

        return await original_renew_lease(
            repository,
            record_id,
            lease_token=lease_token,
            lease_seconds=lease_seconds,
        )

    monkeypatch.setattr(
        AnalysisRepository,
        "renew_lease",
        tracked_renew_lease,
    )

    async def analyzer_operation() -> None:
        nonlocal operation_backend_pid
        nonlocal replacement_backend_pid

        try:
            # Keep the original worker's connection checked out.
            async with session_factory() as worker_session:
                operation_backend_pid = await worker_session.scalar(
                    text("SELECT pg_backend_pid()")
                )

                assert isinstance(operation_backend_pid, int)

                # Another worker replaces the lease through a separate session.
                async with session_factory.begin() as replacement_session:
                    replacement_backend_pid = await replacement_session.scalar(
                        text("SELECT pg_backend_pid()")
                    )

                    assert isinstance(replacement_backend_pid, int)

                    assert replacement_backend_pid != operation_backend_pid

                    result = await replacement_session.execute(
                        update(Analysis)
                        .where(Analysis.id == analysis_id)
                        .values(
                            lease_token=replacement_token,
                            lease_expires_at=replacement_expiry,
                        )
                    )

                    assert result.rowcount == 1

                # Simulate an analyzer that is still processing.
                await asyncio.Event().wait()

        except asyncio.CancelledError:
            cancellation_observed.set()
            raise

    try:
        heartbeat = AnalysisLeaseHeartbeat(
            session_factory=session_factory,
            analysis_id=analysis_id,
            lease_token=lease_token,
            lease_seconds=3,
            renewal_interval_seconds=0.1,
        )

        with pytest.raises(AnalysisLeaseLostError):
            await asyncio.wait_for(
                heartbeat.run(analyzer_operation()),
                timeout=10,
            )

        assert cancellation_observed.is_set()
        assert operation_backend_pid is not None
        assert replacement_backend_pid is not None
        assert heartbeat_backend_pids

        assert replacement_backend_pid != operation_backend_pid

        # The heartbeat must not use the original worker's connection.
        assert all(pid != operation_backend_pid for pid in heartbeat_backend_pids)

        async with session_factory() as session:
            persisted = await session.get(Analysis, analysis_id)

            assert persisted is not None

            # The replacement owner must remain untouched.
            assert persisted.status == "running"
            assert persisted.lease_token == replacement_token
            assert persisted.lease_expires_at == replacement_expiry

    finally:
        await _cleanup_test_records(
            session_factory,
            repository_id,
            pull_request_id,
            analysis_id,
        )
