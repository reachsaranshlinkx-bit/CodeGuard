from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SQLITE_EXPECTED_TABLES = {
    "ai_operations",
    "webhook_deliveries",
    "webhook_jobs",
}

SQLITE_BACKUP_SCRIPT = r"""
import os
import sqlite3
from pathlib import Path

source = Path(
    os.environ.get(
        "CODEGUARD_WEBHOOK_DATABASE_PATH",
        "/data/webhook_deliveries.sqlite3",
    )
)
destination = Path(os.environ["CODEGUARD_BACKUP_DEST"])

if not source.is_file():
    raise SystemExit(f"SQLite source does not exist: {source}")

source_connection = sqlite3.connect(
    f"file:{source}?mode=ro",
    uri=True,
)
destination_connection = sqlite3.connect(destination)

try:
    source_connection.backup(destination_connection)

    integrity = destination_connection.execute(
        "PRAGMA integrity_check"
    ).fetchone()

    if integrity != ("ok",):
        raise RuntimeError(f"SQLite integrity check failed: {integrity}")

    print("SQLite backup created.")
    print("Integrity:", integrity[0])

finally:
    destination_connection.close()
    source_connection.close()
"""


def run(
    command: list[str],
    *,
    capture: bool = False,
) -> str:
    """Run a command from the repository root."""

    result = subprocess.run(
        command,
        cwd=ROOT,
        check=True,
        text=True,
        capture_output=capture,
    )

    return result.stdout if capture else ""


def sha256_file(path: Path) -> str:
    """Calculate a file's SHA-256 digest."""

    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def inspect_sqlite(path: Path) -> dict[str, int]:
    """Validate SQLite integrity and return table row counts."""

    connection = sqlite3.connect(path)

    try:
        connection.execute("PRAGMA query_only = ON")

        integrity = connection.execute("PRAGMA integrity_check").fetchone()

        if integrity != ("ok",):
            raise RuntimeError(f"SQLite backup integrity check failed: {integrity}")

        tables = {
            row[0]
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name NOT LIKE 'sqlite_%'
                """
            )
        }

        missing = SQLITE_EXPECTED_TABLES - tables

        if missing:
            raise RuntimeError(f"SQLite backup is missing tables: {sorted(missing)}")

        counts: dict[str, int] = {}

        for table in sorted(tables):
            query = f'SELECT COUNT(*) FROM "{table}"'
            counts[table] = connection.execute(query).fetchone()[0]

        return counts

    finally:
        connection.close()


def remove_container_file(
    service: str,
    path: str,
) -> None:
    """Remove a temporary backup inside its container."""

    subprocess.run(
        ["docker", "compose", "exec", "-T", service, "rm", "-f", path],
        cwd=ROOT,
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def apply_retention(
    backup_dir: Path,
    *,
    retention_days: int,
) -> int:
    """
    Remove only complete backup sets described by old manifests.

    Manually created backup files without manifests are preserved.
    """

    cutoff = datetime.now(UTC) - timedelta(days=retention_days)

    removed = 0

    for manifest_path in backup_dir.glob("codeguard-backup-*.json"):
        try:
            manifest = json.loads(manifest_path.read_text("utf-8"))

            created_at = datetime.fromisoformat(manifest["created_at"])

            if created_at >= cutoff:
                continue

            for key, prefix in (
                ("postgres", "codeguard-postgres-"),
                ("sqlite", "codeguard-sqlite-"),
            ):
                filename = manifest[key]["file"]

                if Path(filename).name != filename:
                    raise ValueError("Invalid manifest filename.")

                if not filename.startswith(prefix):
                    raise ValueError("Unexpected backup filename.")

                (backup_dir / filename).unlink(missing_ok=True)

            manifest_path.unlink()
            removed += 1

        except (OSError, KeyError, ValueError, json.JSONDecodeError):
            print(
                f"WARNING: Could not apply retention to {manifest_path.name}",
                file=sys.stderr,
            )

    return removed


def create_backup(
    backup_dir: Path,
    *,
    retention_days: int,
) -> Path:
    """Create, verify and record one PostgreSQL/SQLite backup set."""

    backup_dir.mkdir(parents=True, exist_ok=True)

    resolved_dir = backup_dir.resolve()
    resolved_root = ROOT.resolve()

    try:
        resolved_dir.relative_to(resolved_root)
    except ValueError:
        pass
    else:
        raise ValueError("Backup directory must be outside the Git repository.")

    backup_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")

    created_at = datetime.now(UTC).isoformat()

    postgres_name = f"codeguard-postgres-{backup_id}.dump"
    sqlite_name = f"codeguard-sqlite-{backup_id}.sqlite3"
    manifest_name = f"codeguard-backup-{backup_id}.json"

    postgres_final = backup_dir / postgres_name
    sqlite_final = backup_dir / sqlite_name
    manifest_final = backup_dir / manifest_name

    postgres_stage = backup_dir / f"{postgres_name}.partial"
    sqlite_stage = backup_dir / f"{sqlite_name}.partial"

    container_pg = f"/tmp/{postgres_name}"
    container_sqlite = f"/data/.{sqlite_name}"

    if any(
        path.exists()
        for path in (
            postgres_final,
            sqlite_final,
            manifest_final,
            postgres_stage,
            sqlite_stage,
        )
    ):
        raise FileExistsError("Backup identifier already exists.")

    try:
        print("Creating PostgreSQL backup...")

        pg_command = (
            f'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f "{container_pg}"'
        )

        run(
            [
                "docker",
                "compose",
                "exec",
                "-T",
                "postgres",
                "sh",
                "-c",
                pg_command,
            ]
        )

        listing = run(
            [
                "docker",
                "compose",
                "exec",
                "-T",
                "postgres",
                "pg_restore",
                "--list",
                container_pg,
            ],
            capture=True,
        )

        if not listing.strip():
            raise RuntimeError("PostgreSQL archive listing is empty.")

        subprocess.run(
            [
                "docker",
                "cp",
                f"codeguard-postgres:{container_pg}",
                str(postgres_stage),
            ],
            cwd=ROOT,
            check=True,
        )

        if not postgres_stage.is_file() or postgres_stage.stat().st_size == 0:
            raise RuntimeError("PostgreSQL backup is empty.")

        print("PostgreSQL archive verified and copied.")

        print("Creating SQLite backup...")

        encoded_script = base64.b64encode(SQLITE_BACKUP_SCRIPT.encode("utf-8")).decode(
            "ascii"
        )

        run(
            [
                "docker",
                "compose",
                "exec",
                "-T",
                "-e",
                f"CODEGUARD_BACKUP_DEST={container_sqlite}",
                "api",
                "python",
                "-c",
                f"import base64; exec(base64.b64decode('{encoded_script}'))",
            ]
        )

        subprocess.run(
            [
                "docker",
                "cp",
                f"codeguard-api:{container_sqlite}",
                str(sqlite_stage),
            ],
            cwd=ROOT,
            check=True,
        )

        if not sqlite_stage.is_file() or sqlite_stage.stat().st_size == 0:
            raise RuntimeError("SQLite backup is empty.")

        sqlite_counts = inspect_sqlite(sqlite_stage)

        print("SQLite backup verified and copied.")
        print("SQLite rows:", sqlite_counts)

        # Publish final files only after both backup files verify.
        postgres_stage.replace(postgres_final)
        sqlite_stage.replace(sqlite_final)

        manifest = {
            "format_version": 1,
            "backup_id": backup_id,
            "created_at": created_at,
            "postgres": {
                "file": postgres_name,
                "size_bytes": postgres_final.stat().st_size,
                "sha256": sha256_file(postgres_final),
                "archive_verified": True,
            },
            "sqlite": {
                "file": sqlite_name,
                "size_bytes": sqlite_final.stat().st_size,
                "sha256": sha256_file(sqlite_final),
                "integrity": "ok",
                "table_counts": sqlite_counts,
            },
        }

        manifest_stage = backup_dir / f".{manifest_name}.partial"

        try:
            manifest_stage.write_text(
                json.dumps(manifest, indent=2) + "\n",
                encoding="utf-8",
            )
            manifest_stage.replace(manifest_final)
        finally:
            manifest_stage.unlink(missing_ok=True)

        print(f"\nBackup set completed: {backup_id}")
        print(f"Manifest: {manifest_final}")

        removed = apply_retention(
            backup_dir,
            retention_days=retention_days,
        )

        print(f"Expired backup sets removed: {removed}")

        return manifest_final

    finally:
        postgres_stage.unlink(missing_ok=True)
        sqlite_stage.unlink(missing_ok=True)

        remove_container_file("postgres", container_pg)
        remove_container_file("api", container_sqlite)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create verified CodeGuard PostgreSQL and SQLite backups."
    )

    parser.add_argument(
        "--backup-dir",
        default=os.environ.get(
            "CODEGUARD_BACKUP_DIR",
            str(Path.home() / "CodeGuardBackups"),
        ),
    )

    parser.add_argument(
        "--retention-days",
        type=int,
        default=14,
    )

    args = parser.parse_args()

    if args.retention_days < 1:
        parser.error("--retention-days must be at least 1.")

    try:
        manifest = create_backup(
            Path(args.backup_dir).expanduser(),
            retention_days=args.retention_days,
        )

        print(f"\nSUCCESS: {manifest.name}")
        print(f"MANIFEST_PATH={manifest.resolve()}", flush=True)

        return 0

    except (
        OSError,
        RuntimeError,
        ValueError,
        subprocess.CalledProcessError,
    ) as error:
        print(f"\nBACKUP FAILED: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
