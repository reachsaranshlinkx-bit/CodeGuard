from __future__ import annotations

import hashlib
import importlib.util
import json
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKUP_SCRIPT = REPO_ROOT / "ops" / "backup" / "backup_codeguard.py"

SPEC = importlib.util.spec_from_file_location(
    "codeguard_backup_runner",
    BACKUP_SCRIPT,
)

if SPEC is None or SPEC.loader is None:
    raise ImportError(f"Could not load backup runner: {BACKUP_SCRIPT}")

backup_runner = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = backup_runner
SPEC.loader.exec_module(backup_runner)


def create_sqlite_database(
    path: Path,
    *,
    include_all_tables: bool = True,
) -> None:
    """Create a temporary SQLite database for testing."""

    connection = sqlite3.connect(path)

    try:
        connection.execute("CREATE TABLE ai_operations (id INTEGER PRIMARY KEY)")
        connection.execute("CREATE TABLE webhook_deliveries (id INTEGER PRIMARY KEY)")

        if include_all_tables:
            connection.execute("CREATE TABLE webhook_jobs (id INTEGER PRIMARY KEY)")

        connection.executemany(
            "INSERT INTO ai_operations (id) VALUES (?)",
            [(1,), (2,)],
        )
        connection.execute("INSERT INTO webhook_deliveries (id) VALUES (1)")
        connection.commit()
    finally:
        connection.close()


def create_backup_set(
    backup_dir: Path,
    backup_id: str,
    created_at: datetime,
) -> tuple[Path, Path, Path]:
    """Create a lightweight backup set for retention tests."""

    postgres_name = f"codeguard-postgres-{backup_id}.dump"
    sqlite_name = f"codeguard-sqlite-{backup_id}.sqlite3"
    manifest_name = f"codeguard-backup-{backup_id}.json"

    postgres_path = backup_dir / postgres_name
    sqlite_path = backup_dir / sqlite_name
    manifest_path = backup_dir / manifest_name

    postgres_path.write_bytes(b"fake-postgres-backup")
    sqlite_path.write_bytes(b"fake-sqlite-backup")

    manifest = {
        "format_version": 1,
        "backup_id": backup_id,
        "created_at": created_at.isoformat(),
        "postgres": {"file": postgres_name},
        "sqlite": {"file": sqlite_name},
    }

    manifest_path.write_text(
        json.dumps(manifest),
        encoding="utf-8",
    )

    return postgres_path, sqlite_path, manifest_path


def test_sha256_file_returns_expected_digest(tmp_path: Path) -> None:
    path = tmp_path / "sample.dump"
    path.write_bytes(b"CodeGuard backup test")

    expected = hashlib.sha256(b"CodeGuard backup test").hexdigest()

    assert backup_runner.sha256_file(path) == expected


def test_inspect_sqlite_returns_expected_table_counts(
    tmp_path: Path,
) -> None:
    database = tmp_path / "valid.sqlite3"
    create_sqlite_database(database)

    counts = backup_runner.inspect_sqlite(database)

    assert counts == {
        "ai_operations": 2,
        "webhook_deliveries": 1,
        "webhook_jobs": 0,
    }


def test_inspect_sqlite_rejects_missing_expected_tables(
    tmp_path: Path,
) -> None:
    database = tmp_path / "incomplete.sqlite3"

    create_sqlite_database(
        database,
        include_all_tables=False,
    )

    with pytest.raises(
        RuntimeError,
        match="missing tables",
    ):
        backup_runner.inspect_sqlite(database)


def test_retention_removes_expired_backup_set(
    tmp_path: Path,
) -> None:
    old_backup_time = datetime.now(UTC) - timedelta(days=30)

    postgres, sqlite, manifest = create_backup_set(
        tmp_path,
        "old-backup",
        old_backup_time,
    )

    removed = backup_runner.apply_retention(
        tmp_path,
        retention_days=14,
    )

    assert removed == 1
    assert not postgres.exists()
    assert not sqlite.exists()
    assert not manifest.exists()


def test_retention_preserves_recent_and_unmanifested_files(
    tmp_path: Path,
) -> None:
    recent_time = datetime.now(UTC)

    recent_postgres, recent_sqlite, recent_manifest = create_backup_set(
        tmp_path,
        "recent-backup",
        recent_time,
    )

    manual_file = tmp_path / "codeguard-postgres-manual.dump"
    manual_file.write_bytes(b"manually created backup")

    removed = backup_runner.apply_retention(
        tmp_path,
        retention_days=14,
    )

    assert removed == 0
    assert recent_postgres.exists()
    assert recent_sqlite.exists()
    assert recent_manifest.exists()
    assert manual_file.exists()


def test_retention_keeps_malformed_manifest_and_warns(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manifest = tmp_path / "codeguard-backup-malformed.json"

    manifest.write_text(
        '{"created_at": "invalid"}',
        encoding="utf-8",
    )

    removed = backup_runner.apply_retention(
        tmp_path,
        retention_days=14,
    )

    captured = capsys.readouterr()

    assert removed == 0
    assert manifest.exists()
    assert "WARNING" in captured.err


def test_create_backup_rejects_directory_inside_repository(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = tmp_path / "repository"
    backup_dir = repository / "backups"

    repository.mkdir()

    monkeypatch.setattr(
        backup_runner,
        "ROOT",
        repository,
    )

    with pytest.raises(
        ValueError,
        match="outside the Git repository",
    ):
        backup_runner.create_backup(
            backup_dir,
            retention_days=14,
        )
