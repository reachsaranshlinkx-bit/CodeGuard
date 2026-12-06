from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr

from codeguard import worker as worker_module
from codeguard.core.config import Settings


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "webhook_worker_enabled": True,
        "webhook_job_queue_backend": "postgres",
        "database_url": SecretStr(
            "postgresql+psycopg://test:test@127.0.0.1:5434/codeguard_test"
        ),
    }
    values.update(overrides)

    return Settings(_env_file=None, **values)


def test_worker_rejects_disabled_configuration() -> None:
    settings = make_settings(webhook_worker_enabled=False)

    with pytest.raises(RuntimeError, match="WORKER_ENABLED=true"):
        worker_module.validate_worker_settings(settings)


def test_worker_rejects_sqlite_queue_backend() -> None:
    settings = make_settings(webhook_job_queue_backend="sqlite")

    with pytest.raises(RuntimeError, match="BACKEND=postgres"):
        worker_module.validate_worker_settings(settings)


def test_worker_rejects_missing_database_url() -> None:
    settings = make_settings(database_url=None)

    with pytest.raises(RuntimeError, match="CODEGUARD_DATABASE_URL"):
        worker_module.validate_worker_settings(settings)


class FakeConnection:
    async def __aenter__(self) -> FakeConnection:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def execute(self, statement: object) -> None:
        return None


class FakeEngine:
    def __init__(self) -> None:
        self.disposed = False

    def connect(self) -> FakeConnection:
        return FakeConnection()

    async def dispose(self) -> None:
        self.disposed = True


@pytest.mark.asyncio
async def test_worker_initializes_runs_and_closes_resources(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    settings = make_settings(
        webhook_database_path=tmp_path / "webhook.sqlite3",
    )

    engine = FakeEngine()
    provider = SimpleNamespace(aclose=AsyncMock())
    github_instances = []
    captured_worker_arguments = {}

    class FakeGitHubClient:
        def __init__(self, token: str | None = None) -> None:
            self.token = token
            self.aclose = AsyncMock()
            github_instances.append(self)

    async def fake_run_webhook_worker(**kwargs: object) -> None:
        stop_event = kwargs["stop_event"]
        stop_event.set()

    def fake_build_worker(**kwargs: object) -> object:
        captured_worker_arguments.update(kwargs)
        return object()

    monkeypatch.setattr(worker_module, "configure_logging", lambda level: None)
    monkeypatch.setattr(
        worker_module,
        "install_shutdown_handlers",
        lambda stop_event: {},
    )
    monkeypatch.setattr(
        worker_module,
        "restore_shutdown_handlers",
        lambda handlers: None,
    )
    monkeypatch.setattr(
        worker_module,
        "migrate_webhook_database",
        lambda path: None,
    )
    monkeypatch.setattr(
        worker_module,
        "create_database_engine",
        lambda database_url: engine,
    )
    monkeypatch.setattr(
        worker_module,
        "create_session_factory",
        lambda database_engine: object(),
    )
    monkeypatch.setattr(
        worker_module,
        "GitHubClient",
        FakeGitHubClient,
    )
    monkeypatch.setattr(
        worker_module,
        "create_ai_review_provider_selection",
        lambda app_settings: provider,
    )
    monkeypatch.setattr(
        worker_module,
        "build_webhook_job_worker",
        fake_build_worker,
    )
    monkeypatch.setattr(
        worker_module,
        "run_webhook_worker",
        fake_run_webhook_worker,
    )

    await worker_module.run_worker(settings)

    assert engine.disposed is True
    assert provider.aclose.await_count == 1
    assert len(github_instances) == 1
    assert github_instances[0].aclose.await_count == 1

    assert captured_worker_arguments["settings"] is settings
    assert captured_worker_arguments["provider_selection"] is provider


@pytest.mark.asyncio
async def test_worker_disposes_engine_when_database_connection_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    settings = make_settings(
        webhook_database_path=tmp_path / "webhook.sqlite3",
    )

    class FailingConnection(FakeConnection):
        async def execute(self, statement: object) -> None:
            raise RuntimeError("database unavailable")

    class FailingEngine(FakeEngine):
        def connect(self) -> FailingConnection:
            return FailingConnection()

    engine = FailingEngine()

    monkeypatch.setattr(worker_module, "configure_logging", lambda level: None)
    monkeypatch.setattr(
        worker_module,
        "install_shutdown_handlers",
        lambda stop_event: {},
    )
    monkeypatch.setattr(
        worker_module,
        "restore_shutdown_handlers",
        lambda handlers: None,
    )
    monkeypatch.setattr(
        worker_module,
        "migrate_webhook_database",
        lambda path: None,
    )
    monkeypatch.setattr(
        worker_module,
        "create_database_engine",
        lambda database_url: engine,
    )

    with pytest.raises(RuntimeError, match="database unavailable"):
        await worker_module.run_worker(settings)

    assert engine.disposed is True


@pytest.mark.asyncio
async def test_worker_closes_resources_when_provider_initialization_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    settings = make_settings(
        webhook_database_path=tmp_path / "webhook.sqlite3",
    )

    engine = FakeEngine()
    github_instances = []

    class FakeGitHubClient:
        def __init__(self, token: str | None = None) -> None:
            self.aclose = AsyncMock()
            github_instances.append(self)

    def fail_provider_initialization(app_settings):
        raise RuntimeError("provider initialization failed")

    monkeypatch.setattr(worker_module, "configure_logging", lambda level: None)
    monkeypatch.setattr(
        worker_module,
        "install_shutdown_handlers",
        lambda stop_event: {},
    )
    monkeypatch.setattr(
        worker_module,
        "restore_shutdown_handlers",
        lambda handlers: None,
    )
    monkeypatch.setattr(
        worker_module,
        "migrate_webhook_database",
        lambda path: None,
    )
    monkeypatch.setattr(
        worker_module,
        "create_database_engine",
        lambda database_url: engine,
    )
    monkeypatch.setattr(
        worker_module,
        "create_session_factory",
        lambda database_engine: object(),
    )
    monkeypatch.setattr(
        worker_module,
        "GitHubClient",
        FakeGitHubClient,
    )
    monkeypatch.setattr(
        worker_module,
        "create_ai_review_provider_selection",
        fail_provider_initialization,
    )

    with pytest.raises(
        RuntimeError,
        match="provider initialization failed",
    ):
        await worker_module.run_worker(settings)

    assert engine.disposed is True
    assert len(github_instances) == 1
    assert github_instances[0].aclose.await_count == 1
