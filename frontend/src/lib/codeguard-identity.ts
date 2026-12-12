import "server-only";

import { SignJWT } from "jose";

import { requireServerSecret } from "./server-secrets";

const IDENTITY_ISSUER = "codeguard-frontend";
const IDENTITY_AUDIENCE = "codeguard-api";
const IDENTITY_TOKEN_LIFETIME_SECONDS = 120;

export interface CodeGuardIdentity {
  githubUserId?: string | null;
  githubLogin?: string | null;
}

/**
 * Create a short-lived signed identity assertion for the
 * trusted Next.js-to-FastAPI service connection.
 *
 * This helper must only be called by server-side code.
 */
export async function createCodeGuardIdentityToken(
  user: CodeGuardIdentity,
): Promise<string> {
  const githubUserId = user.githubUserId?.trim();

  const githubLogin = user.githubLogin
    ?.trim()
    .toLowerCase();

  if (
    !githubUserId ||
    !/^[1-9]\d{0,19}$/.test(githubUserId) ||
    !githubLogin ||
    githubLogin.length > 39 ||
    !/^[a-z0-9-]+$/.test(githubLogin)
  ) {
    throw new Error(
      "Authenticated GitHub identity is incomplete or invalid.",
    );
  }

  const secret = requireServerSecret(
    "CODEGUARD_IDENTITY_SECRET",
  );

  const key = new TextEncoder().encode(secret);

  if (key.byteLength < 32) {
    throw new Error(
      "CodeGuard identity signing secret is invalid.",
    );
  }

  // Current time in Unix seconds.
  const issuedAt = Math.floor(Date.now() / 1000);

  return new SignJWT({
    github_login: githubLogin,
  })
    .setProtectedHeader({
      alg: "HS256",
      typ: "JWT",
    })
    .setIssuer(IDENTITY_ISSUER)
    .setAudience(IDENTITY_AUDIENCE)
    .setSubject(githubUserId)
    .setIssuedAt(issuedAt)
    .setExpirationTime(
      issuedAt + IDENTITY_TOKEN_LIFETIME_SECONDS,
    )
    .sign(key);
}