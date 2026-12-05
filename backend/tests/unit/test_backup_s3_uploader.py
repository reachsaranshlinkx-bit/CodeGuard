from __future__ import annotations

import hashlib
import importlib.util
import json
from argparse import Namespace
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError

# Load the operational uploader directly from the repository.
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
UPLOADER_PATH = REPOSITORY_ROOT / "ops" / "backup" / "upload_to_s3.py"

SPEC = importlib.util.spec_from_file_location(
    "codeguard_s3_uploader_under_test",
    UPLOADER_PATH,
)

if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"Cannot load uploader: {UPLOADER_PATH}")

uploader = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(uploader)


class FakeStreamingBody:
    def __init__(self, content: bytes) -> None:
        self.buffer = BytesIO(content)

    def iter_chunks(self, chunk_size: int):
        while chunk := self.buffer.read(chunk_size):
            yield chunk

    def close(self) -> None:
        self.buffer.close()


class FakeS3:
    def __init__(
        self,
        *,
        corrupt_first_upload: bool = False,
        fail_upload: bool = False,
    ) -> None:
        self.objects: dict[tuple[str, str], dict[str, Any]] = {}
        self.uploads: list[tuple[str, str]] = []
        self.corrupt_first_upload = corrupt_first_upload
        self.fail_upload = fail_upload
        self.corrupted = False

    def head_object(
        self,
        *,
        Bucket: str,
        Key: str,
    ) -> dict[str, Any]:
        stored = self.objects.get((Bucket, Key))

        if stored is None:
            raise ClientError(
                {
                    "Error": {
                        "Code": "404",
                        "Message": "Object not found",
                    }
                },
                "HeadObject",
            )

        return {
            "ContentLength": len(stored["body"]),
            "Metadata": stored["metadata"],
        }

    def get_object(
        self,
        *,
        Bucket: str,
        Key: str,
    ) -> dict[str, Any]:
        stored = self.objects[(Bucket, Key)]

        return {
            "Body": FakeStreamingBody(stored["body"]),
        }

    def upload_file(
        self,
        Filename: str,
        Bucket: str,
        Key: str,
        ExtraArgs: dict[str, Any],
    ) -> None:
        if self.fail_upload:
            raise ClientError(
                {
                    "Error": {
                        "Code": "AccessDenied",
                        "Message": "Simulated upload failure",
                    }
                },
                "PutObject",
            )

        content = Path(Filename).read_bytes()

        if self.corrupt_first_upload and not self.corrupted:
            content = content[:-1] + bytes([content[-1] ^ 1])
            self.corrupted = True

        self.objects[(Bucket, Key)] = {
            "body": content,
            "metadata": dict(ExtraArgs["Metadata"]),
            "encryption": ExtraArgs["ServerSideEncryption"],
            "content_type": ExtraArgs["ContentType"],
        }

        self.uploads.append((Bucket, Key))


class FakeSTS:
    def __init__(self, account: str, arn: str) -> None:
        self.account = account
        self.arn = arn

    def get_caller_identity(self) -> dict[str, str]:
        return {
            "Account": self.account,
            "Arn": self.arn,
            "UserId": "test-user",
        }


class FakeSession:
    def __init__(
        self,
        s3: FakeS3,
        *,
        account: str = "212102925879",
    ) -> None:
        self.s3 = s3
        self.account = account

    def client(
        self,
        service_name: str,
        **kwargs: Any,
    ) -> Any:
        if service_name == "sts":
            return FakeSTS(
                account=self.account,
                arn=(f"arn:aws:iam::{self.account}:user/codeguard-backup-cli"),
            )

        if service_name == "s3":
            return self.s3

        raise AssertionError(f"Unexpected AWS service: {service_name}")


@pytest.fixture
def backup_case(tmp_path: Path) -> dict[str, Any]:
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()

    backup_id = "20261204T100000Z"

    postgres_content = b"test-postgresql-custom-archive"
    sqlite_content = b"test-sqlite-backup-content"

    postgres_name = f"codeguard-postgres-{backup_id}.dump"
    sqlite_name = f"codeguard-sqlite-{backup_id}.sqlite3"
    manifest_name = f"codeguard-backup-{backup_id}.json"

    postgres_path = backup_dir / postgres_name
    sqlite_path = backup_dir / sqlite_name
    manifest_path = backup_dir / manifest_name

    postgres_path.write_bytes(postgres_content)
    sqlite_path.write_bytes(sqlite_content)

    manifest = {
        "format_version": 1,
        "backup_id": backup_id,
        "created_at": "2026-12-04T10:00:00+00:00",
        "postgres": {
            "file": postgres_name,
            "size_bytes": len(postgres_content),
            "sha256": hashlib.sha256(postgres_content).hexdigest(),
            "archive_verified": True,
        },
        "sqlite": {
            "file": sqlite_name,
            "size_bytes": len(sqlite_content),
            "sha256": hashlib.sha256(sqlite_content).hexdigest(),
            "integrity": "ok",
            "table_counts": {},
        },
    }

    manifest_path.write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )

    args = Namespace(
        backup_dir=str(backup_dir),
        bucket="test-codeguard-backups",
        profile="test-profile",
        region="ap-south-1",
        prefix="codeguard/daily",
    )

    return {
        "args": args,
        "manifest": manifest,
        "manifest_path": manifest_path,
        "postgres_path": postgres_path,
        "sqlite_path": sqlite_path,
        "backup_id": backup_id,
    }


def patch_aws_session(
    monkeypatch: pytest.MonkeyPatch,
    session: FakeSession,
) -> None:
    def create_session(**kwargs: Any) -> FakeSession:
        assert kwargs["profile_name"] == "test-profile"
        assert kwargs["region_name"] == "ap-south-1"
        return session

    monkeypatch.setattr(
        uploader.boto3,
        "Session",
        create_session,
    )


def test_uploads_all_three_files_and_verifies_remote_content(
    backup_case: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_s3 = FakeS3()
    patch_aws_session(
        monkeypatch,
        FakeSession(fake_s3),
    )

    uploader.run(backup_case["args"])

    backup_id = backup_case["backup_id"]
    prefix = f"codeguard/daily/2026/12/{backup_id}"

    expected_keys = {
        (
            "test-codeguard-backups",
            f"{prefix}/{backup_case['postgres_path'].name}",
        ),
        (
            "test-codeguard-backups",
            f"{prefix}/{backup_case['sqlite_path'].name}",
        ),
        (
            "test-codeguard-backups",
            f"{prefix}/{backup_case['manifest_path'].name}",
        ),
    }

    assert set(fake_s3.uploads) == expected_keys
    assert len(fake_s3.uploads) == 3

    # The manifest must be uploaded after both database files.
    assert fake_s3.uploads[-1][1].endswith(".json")

    for stored in fake_s3.objects.values():
        assert stored["encryption"] == "AES256"
        assert stored["metadata"]["sha256"]


def test_second_run_skips_already_verified_objects(
    backup_case: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_s3 = FakeS3()

    patch_aws_session(
        monkeypatch,
        FakeSession(fake_s3),
    )

    uploader.run(backup_case["args"])

    first_upload_count = len(fake_s3.uploads)

    uploader.run(backup_case["args"])

    assert first_upload_count == 3
    assert len(fake_s3.uploads) == first_upload_count


def test_rejects_local_hash_mismatch_before_aws_access(
    backup_case: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = backup_case["postgres_path"]
    original_size = path.stat().st_size

    path.write_bytes(b"X" * original_size)

    def unexpected_aws_access(**kwargs: Any) -> None:
        pytest.fail("AWS must not be accessed for invalid local files.")

    monkeypatch.setattr(
        uploader.boto3,
        "Session",
        unexpected_aws_access,
    )

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        uploader.run(backup_case["args"])


def test_rejects_unexpected_aws_account(
    backup_case: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_s3 = FakeS3()

    patch_aws_session(
        monkeypatch,
        FakeSession(
            fake_s3,
            account="999999999999",
        ),
    )

    with pytest.raises(
        PermissionError,
        match="Unexpected AWS account",
    ):
        uploader.run(backup_case["args"])

    assert fake_s3.uploads == []


def test_fails_when_uploaded_object_bytes_are_corrupted(
    backup_case: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_s3 = FakeS3(corrupt_first_upload=True)

    patch_aws_session(
        monkeypatch,
        FakeSession(fake_s3),
    )

    with pytest.raises(
        RuntimeError,
        match="Remote verification failed",
    ):
        uploader.run(backup_case["args"])

    assert len(fake_s3.uploads) == 1


def test_rejects_path_traversal_in_manifest(
    backup_case: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest = backup_case["manifest"]
    manifest["postgres"]["file"] = "../outside.dump"

    backup_case["manifest_path"].write_text(
        json.dumps(manifest),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Unsafe backup filename"):
        uploader.run(backup_case["args"])

    def unexpected_aws_access(**kwargs: Any) -> None:
        pytest.fail("AWS must not be accessed for an unsafe manifest.")

    monkeypatch.setattr(
        uploader.boto3,
        "Session",
        unexpected_aws_access,
    )


def test_missing_remote_object_is_not_treated_as_verified() -> None:
    fake_s3 = FakeS3()

    result = uploader.remote_object_matches(
        fake_s3,
        "test-codeguard-backups",
        "codeguard/daily/missing.dump",
        100,
        "a" * 64,
    )

    assert result is False


def test_propagates_s3_upload_permission_failure(
    backup_case: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_s3 = FakeS3(fail_upload=True)

    patch_aws_session(
        monkeypatch,
        FakeSession(fake_s3),
    )

    with pytest.raises(ClientError):
        uploader.run(backup_case["args"])


def test_resolve_manifest_uses_explicit_path_instead_of_latest(
    tmp_path,
    monkeypatch,
):
    explicit_manifest = tmp_path / "codeguard-backup-explicit.json"
    newer_manifest = tmp_path / "codeguard-backup-newer.json"

    explicit_manifest.write_text("{}", encoding="utf-8")
    newer_manifest.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(
        uploader,
        "find_latest_manifest",
        lambda backup_dir: newer_manifest,
    )

    result = uploader.resolve_manifest(
        tmp_path,
        str(explicit_manifest),
    )

    assert result == explicit_manifest.resolve()


def test_resolve_manifest_rejects_manifest_outside_backup_directory(
    tmp_path,
):
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()

    outside_manifest = tmp_path / "codeguard-backup-outside.json"
    outside_manifest.write_text("{}", encoding="utf-8")

    with pytest.raises(
        ValueError,
        match="inside the backup directory",
    ):
        uploader.resolve_manifest(
            backup_dir,
            str(outside_manifest),
        )


def test_uses_default_credentials_for_ec2_instance_role(
    backup_case: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_s3 = FakeS3()
    fake_session = FakeSession(fake_s3)

    def create_session(**kwargs: Any) -> FakeSession:
        # EC2 mode must not request the local Windows profile.
        assert kwargs == {
            "region_name": "ap-south-1",
        }
        return fake_session

    monkeypatch.setattr(
        uploader.boto3,
        "Session",
        create_session,
    )

    backup_case["args"].use_default_credentials = True

    uploader.run(backup_case["args"])

    # All three backup files must be uploaded.
    assert len(fake_s3.uploads) == 3

    # The manifest must be uploaded last.
    assert fake_s3.uploads[-1][1].endswith(".json")
