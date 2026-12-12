from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import HTTPException

from codeguard.api.identity import (
    IDENTITY_AUDIENCE,
    IDENTITY_ISSUER,
    GitHubPrincipal,
    require_github_identity,
)
from codeguard.core.config import Settings

IDENTITY_SECRET = "test-identity-secret-value-at-least-32"


def create_token(
    *,
    secret: str = IDENTITY_SECRET,
    subject: str = "987654321",
    login: str = "test-user",
    issuer: str = IDENTITY_ISSUER,
    audience: str = IDENTITY_AUDIENCE,
    expires_in_seconds: int = 120,
) -> str:
    now = datetime.now(UTC)

    payload = {
        "sub": subject,
        "github_login": login,
        "iss": issuer,
        "aud": audience,
        "iat": now,
        "exp": now + timedelta(seconds=expires_in_seconds),
    }

    return jwt.encode(
        payload,
        secret,
        algorithm="HS256",
    )


def create_settings(
    secret: str | None = IDENTITY_SECRET,
) -> Settings:
    return Settings(
        _env_file=None,
        environment="testing",
        identity_secret=secret,
    )


def test_valid_identity_token_returns_github_principal() -> None:
    token = create_token()

    principal = require_github_identity(
        settings=create_settings(),
        identity_token=token,
    )

    assert principal == GitHubPrincipal(
        github_user_id="987654321",
        github_login="test-user",
    )


def test_missing_identity_token_is_rejected() -> None:
    with pytest.raises(HTTPException) as exc_info:
        require_github_identity(
            settings=create_settings(),
            identity_token=None,
        )

    assert exc_info.value.status_code == 401


def test_invalid_signature_is_rejected() -> None:
    token = create_token(secret="different-secret-value-at-least-32")

    with pytest.raises(HTTPException) as exc_info:
        require_github_identity(
            settings=create_settings(),
            identity_token=token,
        )

    assert exc_info.value.status_code == 401


def test_expired_identity_token_is_rejected() -> None:
    token = create_token(expires_in_seconds=-60)

    with pytest.raises(HTTPException) as exc_info:
        require_github_identity(
            settings=create_settings(),
            identity_token=token,
        )

    assert exc_info.value.status_code == 401


@pytest.mark.parametrize(
    ("issuer", "audience"),
    [
        ("untrusted-frontend", IDENTITY_AUDIENCE),
        (IDENTITY_ISSUER, "another-api"),
    ],
)
def test_wrong_issuer_or_audience_is_rejected(
    issuer: str,
    audience: str,
) -> None:
    token = create_token(
        issuer=issuer,
        audience=audience,
    )

    with pytest.raises(HTTPException) as exc_info:
        require_github_identity(
            settings=create_settings(),
            identity_token=token,
        )

    assert exc_info.value.status_code == 401


def test_invalid_github_user_id_is_rejected() -> None:
    token = create_token(subject="not-a-numeric-id")

    with pytest.raises(HTTPException) as exc_info:
        require_github_identity(
            settings=create_settings(),
            identity_token=token,
        )

    assert exc_info.value.status_code == 401


def test_missing_identity_secret_fails_closed() -> None:
    token = create_token()

    with pytest.raises(HTTPException) as exc_info:
        require_github_identity(
            settings=create_settings(None),
            identity_token=token,
        )

    assert exc_info.value.status_code == 503
