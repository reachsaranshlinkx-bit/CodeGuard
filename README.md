# CodeGuard — AI-Powered GitHub Pull Request Reviewer

[![CodeGuard CI](https://github.com/reachsaranshlinkx-bit/CodeGuard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/reachsaranshlinkx-bit/CodeGuard/actions/workflows/ci.yml)

CodeGuard analyzes GitHub pull requests and produces structured, evidence-backed review findings. It combines deterministic Python static analysis with an optional AI review provider, then stores review history so an authenticated developer can inspect previous analyses.

> **Project status:** Core application, local Docker workflows, automated CI and staging validation are implemented. Public production hosting is intentionally not part of this portfolio project. The default AI provider is disabled and GitHub review publishing is disabled.

## What it does

- Retrieves GitHub pull request metadata, changed files and source context.
- Parses Python source with the AST to identify functions, classes, imports and recognizable calls.
- Detects selected risky Python patterns without executing repository code:
  - `PY001`: dynamic code execution through `eval` / `exec`.
  - `PY002`: potentially unsafe command execution.
  - `PY003`: unsafe pickle deserialization.
  - `PY004`: potentially unsafe `yaml.load` usage without a recognized safe loader.
- Builds bounded repository context and validates finding evidence and source locations.
- Supports an optional OpenAI Responses API provider with structured output. It is **not enabled by default**; live provider calls require explicit configuration and credentials.
- Accepts signed GitHub pull request webhooks and stores jobs in a PostgreSQL-backed queue for a dedicated worker.
- Supports GitHub OAuth login, an approved-user allowlist, signed frontend-to-backend identity assertions and requester-scoped review history.
- Generates dry-run GitHub review payloads. Actual publishing requires an explicit request and a server-side feature setting; publishing is disabled by default.

## Architecture

```mermaid
flowchart TD
    User[Developer] --> UI[Next.js Dashboard]
    UI --> Auth[Auth.js GitHub OAuth]
    Auth --> Proxy[Server-side API Proxy]
    Proxy --> API[FastAPI Backend]
    GH[GitHub REST API] <--> API
    Hook[GitHub Webhook] -->|HMAC verified| API
    API --> Queue[(PostgreSQL Webhook Queue)]
    Queue --> Worker[Dedicated Webhook Worker]
    Worker --> GH
    API --> Analyzer[Python AST and Risk Analyzers]
    Analyzer --> Context[Repository Context]
    Context --> AI[Optional AI Provider]
    AI --> Validate[Evidence Validation]
    Analyzer --> Validate
    Validate --> Report[Review Report]
    Report --> DB[(PostgreSQL)]
    DB --> API
    API --> Proxy
    Proxy --> UI
```

The AI provider is configurable and defaults to `disabled`. The application also has SQLite-backed operational stores for webhook delivery and AI-operation state; these remain distinct from the PostgreSQL review persistence and webhook job queue.

## Technology

| Layer | Technologies |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic, HTTPX |
| Static analysis | Python AST, deterministic security rules |
| AI integration | Provider abstraction, OpenAI Responses API adapter, structured output validation |
| Persistence | PostgreSQL, SQLAlchemy 2.x, Alembic; SQLite operational stores |
| Background processing | Dedicated webhook worker, SQLite/PostgreSQL queue adapters |
| Frontend | Next.js, React, TypeScript |
| Authentication | Auth.js with GitHub OAuth; server-side allowlist and identity assertions |
| Testing | Pytest, PostgreSQL integration tests, Vitest, Playwright |
| Quality | Ruff, Mypy, ESLint, TypeScript |
| Local runtime | Docker, Docker Compose, Caddy for the local staging stack |
| CI | GitHub Actions |

## API overview

| Method | Route | Purpose | Access control |
|---|---|---|---|
| GET | `/health` | Health check | Public |
| POST | `/api/v1/reviews` | Analyze a GitHub pull request | API key and verified GitHub identity |
| POST | `/api/v1/reviews/publish` | Generate a dry-run review or publish an approved review | API key; actual publishing also requires the server-side publishing setting |
| POST | `/api/v1/webhooks/github` | Receive GitHub webhook events | GitHub HMAC signature |
| GET | `/api/v1/webhooks/queue/stats` | Read webhook queue statistics | API key |
| GET | `/api/v1/reviews/history` | List the authenticated user's review history | API key and verified GitHub identity |
| GET | `/api/v1/reviews/history/{analysis_id}` | Retrieve one owned analysis | API key and verified GitHub identity |

The FastAPI route definitions and Pydantic schemas are the source of truth for API contracts.

## Run locally

The root Docker Compose file runs the backend API, dedicated worker and PostgreSQL. The Next.js development server runs separately on your machine. The separate staging Compose stack adds the frontend and Caddy, but it requires the local staging environment files and Docker secret files described in the deployment runbook. The staging stack is intended for local integration testing, not public internet exposure.

### Prerequisites

- Git.
- Docker Desktop with Docker Compose.
- Python 3.12 and [uv](https://docs.astral.sh/uv/).
- Node.js 22 and Corepack.
- pnpm 12.15.0.
- A GitHub OAuth App for interactive frontend login.
- A GitHub token with only the repository permissions needed for the repositories you intend to analyze.

### 1. Clone and prepare backend configuration

```powershell
git clone https://github.com/reachsaranshlinkx-bit/CodeGuard.git
Set-Location .\CodeGuard

Copy-Item .\backend\.env.example .\backend\.env
Copy-Item .\backend\.env.postgres.example .\backend\.env.postgres
```

Edit `backend/.env` and `backend/.env.postgres`. Use a unique local PostgreSQL password and set the same password in the PostgreSQL connection URL. Keep URL credentials URL-safe or percent-encode special characters.

Set these backend values in `backend/.env`:

- `CODEGUARD_API_KEY`: a strong random API key.
- `CODEGUARD_GITHUB_TOKEN`: a least-privilege GitHub token for API access.
- `CODEGUARD_IDENTITY_SECRET`: a random secret of at least 32 bytes; the frontend must use the same value.
- `CODEGUARD_DATABASE_URL`: `postgresql+psycopg://codeguard_app:<password>@postgres:5432/codeguard`, with the password matching `backend/.env.postgres`.
- `CODEGUARD_GITHUB_WEBHOOK_SECRET`: set a strong secret when testing signed webhook delivery.

Keep the defaults `CODEGUARD_AI_PROVIDER=disabled` and `CODEGUARD_ENABLE_REVIEW_PUBLISHING=false` unless you deliberately configure and test those integrations.

### 2. Start PostgreSQL, apply migrations and start the backend

```powershell
docker compose up -d postgres

# Apply Alembic migrations to the local application database.
docker compose run --rm api alembic upgrade head

# Start the API and dedicated webhook worker.
docker compose up -d api worker

docker compose ps
(Invoke-WebRequest -Uri "http://localhost:8000/health" -UseBasicParsing).StatusCode
```

Expected health response: HTTP 200. PostgreSQL data is stored in a named Docker volume. To stop the stack without deleting its data, use `docker compose down`; do not add `--volumes` unless you intentionally want to delete the local database.

### 3. Configure and run the frontend

Create a GitHub OAuth App and set its local callback URL to:

`http://localhost:3000/api/auth/callback/github`

Then:

```powershell
Copy-Item .\frontend\.env.example .\frontend\.env.local

Set-Location .\frontend
corepack enable
corepack prepare pnpm@12.15.0 --activate
pnpm install --frozen-lockfile
pnpm dev
```

Edit `frontend/.env.local` before starting the app. Configure the GitHub OAuth client ID and secret, a strong Auth.js secret, your GitHub username in the server-side allowlist, and the backend connection details. For host-based frontend development, use `CODEGUARD_API_BASE_URL=http://localhost:8000`. The API key and identity secret must match the backend values. Do not prefix server-side credentials with `NEXT_PUBLIC_`.

Open [http://localhost:3000](http://localhost:3000) and sign in with an approved GitHub account.

### 4. Local staging stack

The production-style local integration stack is defined in `docker-compose.staging.yml`. It includes Caddy, frontend, API, worker, PostgreSQL and a one-shot migration service. Follow [docs/deployment-runbook.md](docs/deployment-runbook.md) to create local staging environment files and Docker secrets.

The staging configuration binds Caddy to loopback addresses by default and uses local HTTP placeholders. Do not expose it to the public internet or reuse staging secrets in another environment.

## Tests and quality checks

### Backend

Run from `backend/`:

```powershell
uv sync --locked
uv run ruff check src tests
uv run ruff format --check src tests
uv run mypy src
uv run pytest tests/unit -v
```

PostgreSQL integration tests require a separate local test database named `codeguard_test`, reachable at `127.0.0.1:5434`, with migrations applied. The commands below create and migrate that test database using the local Docker PostgreSQL service; replace the password placeholder with the URL-encoded password from `backend/.env.postgres`.

From the repository root:

```powershell
docker compose exec -T postgres psql -U codeguard_app -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE codeguard_test;"

Set-Location .\backend
$testDatabaseUrl = "postgresql+psycopg://codeguard_app:replace-with-url-encoded-password@127.0.0.1:5434/codeguard_test"

$env:CODEGUARD_DATABASE_URL = $testDatabaseUrl
uv run alembic upgrade head
Remove-Item Env:\CODEGUARD_DATABASE_URL

$env:CODEGUARD_TEST_DATABASE_URL = $testDatabaseUrl
uv run pytest tests/integration -v
Remove-Item Env:\CODEGUARD_TEST_DATABASE_URL
```

The integration fixture verifies the database name, loopback host, required tables and expected Alembic revision before using it. Do not point `CODEGUARD_TEST_DATABASE_URL` at your staging or development database. The database creation command is intended for the first setup only; if `codeguard_test` already exists, do not run it again.

### Frontend

Run from `frontend/`:

```powershell
pnpm install --frozen-lockfile
pnpm test
pnpm lint
pnpm exec tsc --noEmit
pnpm build
```

For Playwright, generate a temporary test-only Auth.js secret in the PowerShell session first:

```powershell
$env:AUTH_SECRET = [Convert]::ToHexString(
    [Security.Cryptography.RandomNumberGenerator]::GetBytes(32)
).ToLowerInvariant()

pnpm test:e2e

Remove-Item Env:\AUTH_SECRET
```

The E2E configuration uses fake OAuth credentials and a synthetic test identity. It does not sign in to a real GitHub account.

### Continuous integration

GitHub Actions runs backend quality, PostgreSQL integration, Docker Compose and worker checks, plus frontend unit/E2E, ESLint, TypeScript, Next.js build and frontend Docker build checks. See [the CI workflow](.github/workflows/ci.yml).

## Security notes

- Repository code is treated as untrusted input and is not executed by the analyzers.
- API keys, OAuth secrets and identity-signing secrets are server-side only.
- GitHub webhook signatures are verified before JSON payload processing.
- Manual review history is scoped to the verified GitHub numeric user ID.
- AI-generated candidates are independently checked against repository evidence.
- AI review is disabled by default; GitHub review publishing is disabled by default.
- Local environment files, staging secret files and runtime data must not be committed.
- Keep PostgreSQL and internal application ports off the public internet.

## Known limitations and project status

- Static security analysis currently targets selected Python patterns; this is not a complete security scanner and it does not support all languages.
- AI review requires explicit provider configuration and a valid provider credential. A live external OpenAI call is not part of the default local/CI validation.
- Webhook intake requires a reachable webhook URL and a configured signing secret to validate real GitHub deliveries.
- Backup scripts support PostgreSQL/SQLite backup creation and optional S3 upload/verification. A scheduled backup service is not enabled by the local Compose stack.
- The application has been validated locally and in GitHub Actions. **It is not publicly deployed and is not represented as production-hosted.**

## Documentation

- [System architecture](docs/architecture.md)
- [Database schema](docs/database-schema.md)
- [Deployment architecture](docs/deployment-architecture.md)
- [Local deployment runbook](docs/deployment-runbook.md)
- [Software requirements](docs/requirements.md)
- [Portfolio demo and screenshot checklist](docs/portfolio-demo.md)
- [Portfolio showcase](docs/portfolio-showcase.md)

## Portfolio demonstration

Use [docs/portfolio-demo.md](docs/portfolio-demo.md) for the walkthrough, manual screenshot checklist and resume wording. Capture screenshots from the actual running application; do not use mockups or fabricated review results.
