from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, Header, HTTPException, status

from codeguard.core.config import Settings, get_settings

IDENTITY_ISSUER = "codeguard-frontend"
IDENTITY_AUDIENCE = "codeguard-api"
IDENTITY_ALGORITHM = "HS256"

GITHUB_USER_ID_PATTERN = re.compile(r"^[1-9][0-9]{0,19}$")
GITHUB_LOGIN_PATTERN = re.compile(r"^[a-z0-9-]{1,39}$")


@dataclass(frozen=True, slots=True)
class GitHubPrincipal:
    """Trusted GitHub identity established by JWT verification."""

    github_user_id: str
    github_login: str


def require_github_identity(
    settings: Annotated[Settings, Depends(get_settings)],
    identity_token: Annotated[
        str | None,
        Header(alias="X-CodeGuard-Identity"),
    ] = None,
) -> GitHubPrincipal:
    """Verify the identity assertion issued by the trusted frontend."""

    secret = (
        settings.identity_secret.get_secret_value()
        if settings.identity_secret is not None
        else ""
    )

    if len(secret.encode("utf-8")) < 32:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity authentication is not configured.",
        )

    if (
        identity_token is None
        or not identity_token.strip()
        or len(identity_token) > 8192
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid identity token.",
        )

    try:
        claims = jwt.decode(
            identity_token,
            secret,
            algorithms=[IDENTITY_ALGORITHM],
            issuer=IDENTITY_ISSUER,
            audience=IDENTITY_AUDIENCE,
            options={
                "require": [
                    "sub",
                    "iss",
                    "aud",
                    "iat",
                    "exp",
                    "github_login",
                ],
            },
            leeway=5,
        )
    except (jwt.InvalidTokenError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired identity token.",
        ) from exc

    github_user_id = claims.get("sub")
    github_login = claims.get("github_login")

    if (
        not isinstance(github_user_id, str)
        or not GITHUB_USER_ID_PATTERN.fullmatch(github_user_id)
        or not isinstance(github_login, str)
        or not GITHUB_LOGIN_PATTERN.fullmatch(github_login)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid GitHub identity claims.",
        )

    return GitHubPrincipal(
        github_user_id=github_user_id,
        github_login=github_login,
    )
