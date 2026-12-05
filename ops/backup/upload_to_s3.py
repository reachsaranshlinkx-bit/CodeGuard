from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

DEFAULT_BUCKET = "codeguard-backups-31e82017-212102925879-ap-south-1-an"
DEFAULT_PROFILE = "codeguard-backup"
DEFAULT_REGION = "ap-south-1"
DEFAULT_PREFIX = "codeguard/daily"
EXPECTED_ACCOUNT_ID = "212102925879"

CHUNK_SIZE = 1024 * 1024


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(
            lambda: file.read(CHUNK_SIZE),
            b"",
        ):
            digest.update(chunk)

    return digest.hexdigest()


def sha256_stream(body: Any) -> str:
    digest = hashlib.sha256()

    try:
        for chunk in body.iter_chunks(chunk_size=CHUNK_SIZE):
            if chunk:
                digest.update(chunk)
    finally:
        body.close()

    return digest.hexdigest()


def find_latest_manifest(backup_dir: Path) -> Path:
    manifests = list(backup_dir.glob("codeguard-backup-*.json"))

    if not manifests:
        raise FileNotFoundError(f"No completed backup manifest found in {backup_dir}")

    return max(
        manifests,
        key=lambda path: path.stat().st_mtime_ns,
    )


def resolve_manifest(
    backup_dir: Path,
    manifest_arg: str | None,
) -> Path:
    """Resolve either an explicitly supplied manifest or the latest one."""

    resolved_backup_dir = backup_dir.resolve()

    if manifest_arg is None:
        return find_latest_manifest(resolved_backup_dir)

    candidate = Path(manifest_arg).expanduser()

    if not candidate.is_absolute():
        candidate = resolved_backup_dir / candidate

    manifest_path = candidate.resolve()

    if manifest_path.parent != resolved_backup_dir:
        raise ValueError(
            "Manifest must be located directly inside the backup directory."
        )

    if not manifest_path.is_file():
        raise FileNotFoundError(manifest_path)

    if not re.fullmatch(
        r"codeguard-backup-[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.json",
        manifest_path.name,
    ):
        raise ValueError("Invalid backup manifest filename.")

    return manifest_path


def safe_filename(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("Backup filename is missing.")

    if (
        value in {".", ".."}
        or "/" in value
        or "\\" in value
        or Path(value).name != value
    ):
        raise ValueError(f"Unsafe backup filename: {value!r}")

    return value


def validate_local_file(
    backup_dir: Path,
    filename: str,
    expected_size: int,
    expected_hash: str,
) -> tuple[Path, str]:
    filename = safe_filename(filename)

    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected_hash):
        raise ValueError(f"Invalid SHA-256 in manifest for {filename}")

    path = (backup_dir / filename).resolve()

    if path.parent != backup_dir.resolve():
        raise ValueError(f"Backup file is outside backup directory: {filename}")

    if not path.is_file():
        raise FileNotFoundError(path)

    actual_size = path.stat().st_size
    if actual_size != expected_size:
        raise ValueError(
            f"Size mismatch for {filename}: expected {expected_size}, got {actual_size}"
        )

    actual_hash = sha256_file(path)

    if actual_hash.lower() != expected_hash.lower():
        raise ValueError(f"SHA-256 mismatch for {filename}")

    return path, actual_hash


def remote_object_matches(
    s3: Any,
    bucket: str,
    key: str,
    expected_size: int,
    expected_hash: str,
) -> bool:
    try:
        head = s3.head_object(
            Bucket=bucket,
            Key=key,
        )
    except ClientError as exc:
        error_code = exc.response.get("Error", {}).get("Code")

        if error_code in {
            "404",
            "NoSuchKey",
            "NotFound",
        }:
            return False

        raise

    if head.get("ContentLength") != expected_size:
        return False

    remote_metadata = head.get("Metadata", {})

    if remote_metadata.get("sha256") != expected_hash:
        return False

    # Verify actual remote bytes, not just metadata or ETag.
    response = s3.get_object(
        Bucket=bucket,
        Key=key,
    )

    remote_hash = sha256_stream(response["Body"])

    return remote_hash == expected_hash


def upload_and_verify(
    s3: Any,
    bucket: str,
    key: str,
    path: Path,
    digest: str,
    content_type: str,
) -> None:
    size = path.stat().st_size

    if remote_object_matches(
        s3,
        bucket,
        key,
        size,
        digest,
    ):
        print(f"ALREADY VERIFIED: s3://{bucket}/{key}")
        return

    print(f"UPLOADING: {path.name}")

    s3.upload_file(
        str(path),
        bucket,
        key,
        ExtraArgs={
            "ServerSideEncryption": "AES256",
            "ContentType": content_type,
            "Metadata": {
                "sha256": digest,
            },
        },
    )

    if not remote_object_matches(
        s3,
        bucket,
        key,
        size,
        digest,
    ):
        raise RuntimeError(f"Remote verification failed: s3://{bucket}/{key}")

    print(f"VERIFIED: s3://{bucket}/{key}")


def run(args: argparse.Namespace) -> None:
    backup_dir = Path(args.backup_dir).expanduser().resolve()

    if not backup_dir.is_dir():
        raise FileNotFoundError(f"Backup directory does not exist: {backup_dir}")

    manifest_path = resolve_manifest(
        backup_dir,
        getattr(args, "manifest", None),
    )

    with manifest_path.open(
        "r",
        encoding="utf-8",
    ) as file:
        manifest = json.load(file)

    backup_id = manifest["backup_id"]

    if not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}",
        backup_id,
    ):
        raise ValueError("Invalid backup_id in manifest.")

    created_at = datetime.fromisoformat(manifest["created_at"])

    if created_at.tzinfo is None:
        raise ValueError("Manifest created_at must include a timezone.")

    created_at = created_at.astimezone(UTC)

    postgres = manifest["postgres"]
    sqlite = manifest["sqlite"]

    if postgres.get("archive_verified") is not True:
        raise ValueError("PostgreSQL archive is not verified in manifest.")

    if sqlite.get("integrity") != "ok":
        raise ValueError("SQLite integrity is not OK in manifest.")

    # Validate both database backups against the manifest.
    postgres_path, postgres_hash = validate_local_file(
        backup_dir,
        postgres["file"],
        int(postgres["size_bytes"]),
        postgres["sha256"],
    )

    sqlite_path, sqlite_hash = validate_local_file(
        backup_dir,
        sqlite["file"],
        int(sqlite["size_bytes"]),
        sqlite["sha256"],
    )

    manifest_hash = sha256_file(manifest_path)

    print(f"Backup ID: {backup_id}")
    print("Local PostgreSQL backup: verified")
    print("Local SQLite backup: verified")
    print("Local manifest: verified")

    if getattr(args, "use_default_credentials", False):
        # EC2: use the instance role through Boto3's default credential chain.
        session = boto3.Session(
            region_name=args.region,
        )
    else:
        # Local Windows: preserve the existing named AWS profile.
        session = boto3.Session(
            profile_name=args.profile,
            region_name=args.region,
        )

    # Verify account before accessing the bucket.
    identity = session.client("sts").get_caller_identity()

    if identity["Account"] != EXPECTED_ACCOUNT_ID:
        raise PermissionError("Unexpected AWS account. Upload cancelled.")

    print(f"AWS identity: {identity['Arn']}")

    s3 = session.client(
        "s3",
        region_name=args.region,
        config=Config(
            retries={
                "max_attempts": 5,
                "mode": "standard",
            }
        ),
    )

    date_prefix = created_at.strftime("%Y/%m")

    prefix = f"{args.prefix.strip('/')}/{date_prefix}/{backup_id}"

    # Upload database files first.
    upload_and_verify(
        s3,
        args.bucket,
        f"{prefix}/{postgres_path.name}",
        postgres_path,
        postgres_hash,
        "application/octet-stream",
    )

    upload_and_verify(
        s3,
        args.bucket,
        f"{prefix}/{sqlite_path.name}",
        sqlite_path,
        sqlite_hash,
        "application/vnd.sqlite3",
    )

    # Upload manifest last as the completed-backup marker.
    upload_and_verify(
        s3,
        args.bucket,
        f"{prefix}/{manifest_path.name}",
        manifest_path,
        manifest_hash,
        "application/json",
    )

    print("\nSUCCESS: All backup objects uploaded and verified.")
    print(f"S3 location: s3://{args.bucket}/{prefix}/")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Upload and verify CodeGuard database backups in S3."
    )

    parser.add_argument(
        "--backup-dir",
        required=True,
    )
    parser.add_argument(
        "--manifest",
        default=None,
        help="Exact backup manifest to upload.",
    )
    parser.add_argument(
        "--bucket",
        default=DEFAULT_BUCKET,
    )
    parser.add_argument(
        "--profile",
        default=DEFAULT_PROFILE,
    )
    parser.add_argument(
        "--use-default-credentials",
        action="store_true",
        help=(
            "Use the default AWS credential chain, "
            "including EC2 instance-role credentials."
        ),
    )
    parser.add_argument(
        "--region",
        default=DEFAULT_REGION,
    )
    parser.add_argument(
        "--prefix",
        default=DEFAULT_PREFIX,
    )

    return parser.parse_args()


def main() -> int:
    args = parse_args()

    try:
        run(args)
        return 0
    except (
        BotoCoreError,
        ClientError,
        OSError,
        KeyError,
        TypeError,
        ValueError,
        PermissionError,
        RuntimeError,
    ) as exc:
        print(
            f"BACKUP UPLOAD FAILED: {exc}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
