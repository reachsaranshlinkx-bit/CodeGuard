# CodeGuard frontend

The CodeGuard frontend is a Next.js application that provides the authenticated developer dashboard, GitHub pull request review submission and requester-scoped review history.

## Responsibilities

- GitHub OAuth authentication through Auth.js.
- Server-side approved-GitHub-user allowlist.
- Server-side proxy from Next.js to the FastAPI backend.
- Short-lived signed GitHub identity assertions for backend requests.
- Review submission, report display and saved review history.
- Runtime validation of backend responses before rendering.

Backend API credentials and identity-signing secrets must remain server-side. Never expose them through `NEXT_PUBLIC_*` variables.

## Prerequisites

- Node.js 22.
- Corepack.
- pnpm 12.15.0.
- A running CodeGuard backend API at `http://localhost:8000`.
- A GitHub OAuth App configured for local development.

## Local setup

From the repository root:

```powershell
Copy-Item .\frontend\.env.example .\frontend\.env.local
Set-Location .\frontend

corepack enable
corepack prepare pnpm@12.15.0 --activate
pnpm install --frozen-lockfile
pnpm dev
```

Configure `.env.local` before starting the app:

| Variable | Purpose |
|---|---|
| `AUTH_GITHUB_ID` | GitHub OAuth client ID |
| `AUTH_GITHUB_SECRET` | GitHub OAuth client secret |
| `AUTH_SECRET` | Auth.js session secret |
| `AUTH_URL` | Local application URL, normally `http://localhost:3000` |
| `AUTH_TRUST_HOST` | Set to `true` for local trusted-host operation |
| `CODEGUARD_ALLOWED_GITHUB_USERS` | Comma-separated approved GitHub logins |
| `CODEGUARD_API_BASE_URL` | Backend URL reachable by the Next.js server |
| `CODEGUARD_API_KEY` | Must match the backend API key |
| `CODEGUARD_IDENTITY_SECRET` | Must match the backend identity secret |

Set the GitHub OAuth callback URL to `http://localhost:3000/api/auth/callback/github`. For local host-based development, set `CODEGUARD_API_BASE_URL=http://localhost:8000`. In Docker staging, the corresponding internal address is `http://api:8000`.

The `AUTH_SECRET`, `AUTH_GITHUB_SECRET`, `CODEGUARD_API_KEY` and `CODEGUARD_IDENTITY_SECRET` values are sensitive. Never commit `.env.local`.

## Commands

```powershell
pnpm dev
pnpm test
pnpm test:e2e
pnpm lint
pnpm exec tsc --noEmit
pnpm build
```

Playwright E2E tests use a synthetic Auth.js session. Before running them locally, set a temporary test secret in the parent PowerShell session:

```powershell
$env:AUTH_SECRET = [Convert]::ToHexString(
    [Security.Cryptography.RandomNumberGenerator]::GetBytes(32)
).ToLowerInvariant()

pnpm test:e2e

Remove-Item Env:\AUTH_SECRET
```

The Playwright configuration supplies fake OAuth client values and a synthetic test identity; it does not use a real GitHub OAuth account.

For complete application setup, refer to the [root README](../README.md) and [deployment runbook](../docs/deployment-runbook.md).
