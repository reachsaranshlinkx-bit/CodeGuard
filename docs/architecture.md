
# CodeGuard — System Architecture

- **Document status:** Architecture baseline updated through M20.3.
- **Architecture review:** Pending final local reproducibility and portfolio walkthrough review; public production deployment is outside the current acceptance target.
- **Current implementation:** M19.4 staging security foundation and M20.3 GitHub identity-scoped review history, built on the earlier M11.3 PostgreSQL webhook queue.

---

## 1. Architecture Overview

CodeGuard is an AI-powered GitHub Pull Request Reviewer designed to analyze code changes, retrieve relevant repository context, identify potential risks, and generate evidence-backed review recommendations.

The application uses a modular backend architecture with a controlled analysis pipeline.

The architecture separates deterministic code analysis from AI-based reasoning.

The initial implementation supported manual pull request analysis for Python repositories. GitHub webhook ingestion and background job processing have since been introduced incrementally, with the PostgreSQL queue implementation documented in M11.3.

Additional languages and frontend functionality will be introduced incrementally.

## 2. Architecture Principles

1. Deterministic analysis handles verifiable code checks.
2. LLMs assist with reasoning and recommendations.
3. Every finding must be supported by repository evidence.
4. AI-generated outputs must pass structured validation.
5. Repository content must be treated as untrusted input.
6. Arbitrary repository code must never be executed.
7. Components must have clearly defined responsibilities.
8. Every important component must be independently testable.
9. RAG and agent orchestration must be introduced only when justified.
10. Human approval is required before publishing GitHub reviews.

## 3. High-Level System Architecture

The system consists of the following major components.

| Component | Responsibility |
|---|---|
| Next.js Frontend | Dashboard and review report interface |
| FastAPI Backend | API endpoints and application coordination |
| Authentication | Secure user and GitHub authorization |
| GitHub Adapter | Communicates with the GitHub REST API |
| Diff Processor | Parses and normalizes PR changes |
| Static Analyzer | Performs deterministic code analysis |
| Repository Context | Retrieves related code and tests |
| AI Review Engine | Generates structured review recommendations |
| Finding Validator | Checks AI findings against repository evidence |
| Risk Analyzer | Calculates explainable PR risk |
| Report Generator | Generates structured review reports |
| PostgreSQL | Stores analysis history and findings |
| Worker | Processes queued GitHub webhook jobs |

## 4. Architecture Diagram

```mermaid
flowchart TD
    DEV["Developer"]
    UI["Next.js Dashboard"]
    API["FastAPI Backend"]
    AUTH["Authentication and Validation"]
    ORCH["PR Analysis Orchestrator"]

    GH["GitHub API Adapter"]
    DIFF["Diff Processor"]
    CLASS["Changed File Classification"]
    AST["Static Code Analyzer"]
    CTX["Repository Context Retrieval"]
    AI["AI Review Engine"]
    VALID["Finding and Evidence Validator"]
    RISK["Risk Analyzer"]
    REPORT["Report Generator"]

    DB[("PostgreSQL")]
    PUB["Human-Approved GitHub Publishing"]

    DEV --> UI
    UI --> API
    API --> AUTH
    AUTH --> ORCH

    ORCH --> GH
    GH --> DIFF
    DIFF --> CLASS
    CLASS --> AST
    AST --> CTX
    CTX --> AI
    AI --> VALID
    VALID --> RISK
    RISK --> REPORT

    REPORT --> DB
    REPORT --> UI
    REPORT -.-> PUB
    PUB --> GH
```

## 5. Pull Request Analysis Data Flow

The initial application will use a manual PR analysis workflow.

### Step 1 — User Request

The user provides:

- GitHub repository.
- Pull request number.

The frontend submits the request to FastAPI.

### Step 2 — GitHub Integration

The GitHub adapter retrieves:

- Repository metadata.
- Pull request metadata.
- Base commit SHA.
- Head commit SHA.
- Changed filenames.
- Available code patches.
- Relevant file contents when required.

GitHub API pagination, rate limits, timeouts, and errors must be handled.

### Step 3 — Diff Processing

The diff processor:

- Parses unified diffs.
- Identifies added lines.
- Identifies removed lines.
- Identifies modified files.
- Preserves source-line information.
- Maintains GitHub-compatible diff positions where possible.

Deleted, renamed, binary, and unavailable files must be handled explicitly.

### Step 4 — Static Code Analysis

The static analyzer processes supported source files.

For Python files, use Python AST to extract:

- Functions.
- Classes.
- Imports.
- Recognizable function calls.
- Source-line information.
- Selected risky patterns.

Identify which functions and classes are affected by the PR.

### Step 5 — Repository Context Retrieval

Retrieve relevant repository evidence:

- Changed function definitions.
- Function callers where feasible.
- Imported dependencies.
- Related implementation files.
- Existing test files.
- Relevant neighboring code.

Initially use deterministic repository search and dependency analysis.

### Step 6 — AI Review

The AI review engine receives a bounded context package.

It can investigate:

- Potential bugs.
- Error handling.
- Security concerns.
- Reliability issues.
- Edge cases.
- Missing test scenarios.
- Design improvements.

The AI engine must return structured findings.

### Step 7 — Finding Validation

Validate each finding against available repository evidence.

Check:

- File existence.
- Source-code evidence.
- Line references.
- Evidence consistency.
- Supported analysis scope.

Reject unsupported findings.

Distinguish deterministic findings from AI-generated potential issues.

### Step 8 — Risk Assessment

Calculate an explainable risk assessment using deterministic signals.

Consider:

- Finding severity.
- Number of affected components.
- Security-sensitive changes.
- Error-handling changes.
- Dependency changes.

### Step 9 — Report Generation

Generate a review report containing:

- PR summary.
- Files analyzed.
- Affected components.
- Findings.
- Evidence.
- Severity.
- Confidence.
- Recommended tests.
- Overall risk.
- Analysis limitations.

### Step 10 — Optional GitHub Publishing

Allow the user to approve the generated review before publishing it to GitHub.

Never automatically approve, reject, or merge a pull request.

## 6. Backend Architecture

The backend will use FastAPI and a modular Python package structure.

### api/

Responsibilities:

- HTTP endpoints.
- Request validation.
- Response serialization.
- API versioning.
- Dependency injection.

### core/

Responsibilities:

- Application settings.
- Environment configuration.
- Logging.
- Security utilities.
- Shared configuration.

### schemas/

Responsibilities:

- Pydantic request models.
- Pydantic response models.
- Review finding schemas.
- Analysis result schemas.

### github/

Responsibilities:

- GitHub API client.
- Authentication handling.
- Repository retrieval.
- Pull request retrieval.
- Changed-file retrieval.
- Rate-limit handling.

### diff/

Responsibilities:

- Unified diff parsing.
- Change classification.
- Added and removed line mapping.
- File rename handling.
- Diff position tracking.

### analyzers/

Responsibilities:

- Python AST analysis.
- Function and class extraction.
- Import extraction.
- Function-call analysis.
- Static risk detection.

Tree-sitter can be introduced later for multi-language parsing.

### context/

Responsibilities:

- Related source retrieval.
- Caller identification.
- Dependency investigation.
- Test discovery.
- Context size management.

### review/

Responsibilities:

- PR analysis orchestration.
- Review findings.
- Finding validation.
- Risk scoring.
- Report generation.

### ai/

Responsibilities:

- AI provider interface.
- Mock provider.
- LLM integration.
- Prompt management.
- Structured output handling.
- Provider-neutral execution timing, token usage, and durable telemetry.

AI telemetry is kept separate from review findings. Provider request latency
covers the provider HTTP request/response only; total AI execution latency covers
provider review and independent evidence assessment. Queue wait is unavailable
unless both enqueue and worker-start boundaries can be measured reliably.
Durations use a monotonic in-process clock. Evaluation latency percentiles use
the nearest-rank method (`ceil(p * n)`, one-based), excluding unavailable samples
and reporting a sample count for each timing boundary. Synthetic and runtime
measurements retain source labels rather than being presented as provider data.

Provider usage is recorded only when the response includes valid token counts.
Missing or malformed optional usage does not invalidate an otherwise valid
review. Durable AI results use serialization version 2 for telemetry and
continue decoding version 1 results with telemetry unavailable. Evaluation cost
estimates require an explicit versioned pricing configuration matching the exact
provider and model; no default model prices are assumed. Costs use decimal
arithmetic and are rounded to eight decimal places using half-up rounding.
Cost per verified finding uses evaluation true-positive finding matches as its
denominator and is unavailable when there are no verified matches.

### db/

Responsibilities:

- SQLAlchemy models.
- Database sessions.
- Database repositories.
- Alembic migrations.

### workers/

The dedicated webhook worker is implemented and processes queued
GitHub webhook jobs using the configured SQLite or PostgreSQL queue
backend.

Manual review analysis and webhook job processing remain separate
workflows.

## 7. API Boundaries

### Initial Proposed API

The following table records the original API design and is retained for historical context. It does not represent the current route inventory.

| Method | Endpoint | Responsibility |
|---|---|---|
| GET | /health | Health check |
| POST | /api/v1/reviews/analyze | Start manual PR analysis |
| GET | /api/v1/reviews/{review_id} | Retrieve analysis report |
| GET | /api/v1/reviews | List analysis history |

### Currently Implemented API

| Method | Endpoint | Responsibility | Access control |
|---|---|---|---|
| GET | /health | Application health | Public |
| POST | /api/v1/reviews | Submit a manual PR review | API key and verified GitHub identity |
| POST | /api/v1/reviews/publish | Generate a dry-run review or publish an approved review | API key; actual publishing also requires the server-side publishing setting |
| POST | /api/v1/webhooks/github | Receive GitHub webhook events | GitHub webhook signature verification |
| GET | /api/v1/webhooks/queue/stats | Retrieve webhook queue statistics | API key |
| GET | /api/v1/reviews/history | Retrieve requester-owned review history | API key and verified GitHub identity |
| GET | /api/v1/reviews/history/{analysis_id} | Retrieve requester-owned analysis detail | API key and verified GitHub identity |

The FastAPI route definitions and Pydantic schemas are the source of truth for implemented API contracts.

Additional endpoints may be introduced in future milestones when new functionality is implemented.

## 8. Database Architecture

PostgreSQL will store persistent application data.

Proposed entities:

### User

Stores application user information.

### Repository

Stores connected repository metadata and ownership information.

### PullRequest

Stores repository reference, PR number, branch information, and commit identifiers.

### Analysis

Stores analysis execution status, timestamps, and overall risk assessment.

### Finding

Stores review findings, severity, confidence, evidence, and source-line references.

### TestRecommendation

Stores recommended test scenarios and their supporting evidence.

### WebhookEvent

Stores webhook event identifiers and processing status for deduplication.

Database models, repositories and migrations have been implemented
incrementally, beginning with the persistence and webhook queue
milestones. M20.3 additionally introduced analysis requester
ownership and trigger-source classification.

GitHub access tokens must not be stored as plaintext.

Do not persist entire repository contents unnecessarily.

## 9. AI Review Architecture

The AI review engine will use a provider abstraction.

Initial development:

- Implement a deterministic mock provider.
- Define Pydantic review schemas.
- Create repeatable test fixtures.
- Test malformed model outputs.
- Validate findings independently of the provider.

Later:

- Integrate a real LLM provider.
- Use structured model outputs.
- Implement bounded retries and timeouts.
- Measure token consumption.
- Evaluate precision and false positives.

The AI provider must never determine whether its own findings are valid.

Finding validation remains a separate deterministic responsibility.

## 10. Security Architecture

The application must follow these security principles.

### GitHub Security

- Use a GitHub App for production integration.
- Apply least-privilege permissions.
- Protect credentials.
- Validate webhook signatures.
- Avoid unnecessary access to repository data.

### Repository Security

- Treat source files as untrusted input.
- Reject path traversal.
- Apply file-size limits.
- Filter sensitive files.
- Avoid executing repository code.
- Avoid installing untrusted dependencies.

### AI Security

- Treat code, comments, commit messages, and PR descriptions as untrusted data.
- Protect against prompt injection.
- Redact secrets before sending context to an external model.
- Validate all structured outputs.
- Reject unsupported findings.

### Application Security

- Validate all API inputs.
- Keep secrets outside Git.
- Use environment-based configuration.
- Apply timeouts and resource limits.
- Protect sensitive logs.

## 11. Reliability and Error Handling

The system must implement:

- HTTP timeouts.
- Bounded retry policies.
- Exponential backoff where appropriate.
- GitHub rate-limit handling.
- Structured logging.
- Graceful error handling.
- Idempotent processing.
- Database transactions.
- Analysis status tracking.
- Concurrency limits.
- Recovery from partial analysis failures.

A failed AI request must not erase successfully collected deterministic evidence.

## 12. Technology Stack

| Component | Technology |
|---|---|
| Language | Python 3.12 |
| Backend | FastAPI |
| Frontend | Next.js, React, TypeScript |
| API client | HTTPX |
| GitHub | GitHub REST API |
| Code parsing | Python AST |
| Multi-language parsing | Tree-sitter |
| AI | OpenAI API |
| Validation | Pydantic |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Migrations | Alembic |
| Testing | Pytest |
| Frontend testing | Vitest and Playwright |
| Dependency management | uv |
| CI/CD | GitHub Actions |
| Containers | Docker and Docker Compose |
| Monitoring | Structured logging and metrics |

LangGraph, MCP, RAG, and vector databases are optional architectural extensions, not initial dependencies.

They will be introduced only when a measurable engineering requirement justifies them.

## 13. Development Architecture Phases

The implementation will follow the development milestones.

| Phase | Main responsibility |
|---|---|
| M0 | Requirements and architecture |
| M1 | Backend project foundation |
| M2 | GitHub integration |
| M3 | Static code analysis |
| M4 | Repository context |
| M5 | AI review engine |
| M6 | Risk analysis and test recommendations |
| M7 | Database and persistence |
| M8 | Webhooks and background processing |
| M9 | Frontend |
| M10 | GitHub review publishing |
| M11 | Evaluation and reliability |
| M12 | Production deployment |
| M13 | Portfolio and interview preparation |

Implement and test each milestone before progressing.

## 14. Existing Project Reuse Strategy

CodeGuard will be developed as an independent repository.

Existing projects will be used selectively as engineering references.

| Repository | Reusable concepts |
|---|---|
| AI Codebase Assistant MCP | Python AST, MCP security, AI provider abstraction |
| SupportFlow AI | FastAPI, PostgreSQL, SQLAlchemy, Alembic, frontend patterns |
| FastAPI Docker Deployment | Docker and deployment patterns |

The existing repositories will remain independent.

CodeGuard will implement its own:

- GitHub PR integration.
- Diff processing.
- PR analysis pipeline.
- Repository context retrieval.
- AI review engine.
- Evidence validation.
- Risk analysis.
- Evaluation benchmark.

No existing application will become a runtime dependency of CodeGuard.

All reused code must be reviewed, tested and adapted to CodeGuard's requirements.

## 15. Architecture Decisions and Constraints

1. Start with a modular monolithic backend.
2. Start with manual PR analysis.
3. Support Python repositories initially.
4. Use deterministic repository retrieval before introducing RAG.
5. Use a mock AI provider before configuring paid AI APIs.
6. Avoid multi-agent orchestration initially.
7. Introduce background workers when required.
8. Add PostgreSQL during the persistence milestone.
9. Keep GitHub publishing behind explicit human approval.
10. Avoid microservices and Kubernetes without a concrete requirement.

---


## Implementation Update — M11.3: PostgreSQL Webhook Job Queue

The application supports two webhook job queue backends:

- **SQLite:** Default backend, preserving the existing local development behavior.
- **PostgreSQL:** Persistent queue backend selected through
  `CODEGUARD_WEBHOOK_JOB_QUEUE_BACKEND=postgres`.

The PostgreSQL backend requires `CODEGUARD_DATABASE_URL`.

### Queue Architecture

The PostgreSQL implementation uses:

- `WebhookJobRecord` as the SQLAlchemy model.
- `PostgresWebhookJobRepository` for persistence and job lifecycle operations.
- `PostgresWebhookJobQueueAdapter` to implement the asynchronous queue protocol.
- The existing webhook worker to process queued jobs.

The `webhook_jobs` table stores delivery identity, GitHub event information,
pull request details, job status, attempt count, retry availability,
lease expiration, and error information.

### Reliability and Concurrency

The PostgreSQL queue supports:

- Idempotent enqueueing using the GitHub delivery ID.
- Atomic concurrent job claiming with PostgreSQL row locking and
  `SKIP LOCKED`.
- Lease renewal and protection against stale worker attempts.
- Bounded retries and permanent failure after the configured
  maximum number of attempts.
- Recovery of expired processing leases after application restarts.

The repository does not commit transactions independently.
Transaction boundaries are owned by the queue adapter.

### Separation of Operational Stores

M11.3 migrates the webhook job queue to PostgreSQL.
The existing SQLite webhook delivery store and AI-operation execution
store remain separate and are not migrated by this milestone.

### Configuration

- `CODEGUARD_WEBHOOK_JOB_QUEUE_BACKEND=sqlite` selects SQLite.
- `CODEGUARD_WEBHOOK_JOB_QUEUE_BACKEND=postgres` selects PostgreSQL.
- `CODEGUARD_DATABASE_URL` supplies the PostgreSQL connection URL.
- `CODEGUARD_WEBHOOK_WORKER_ENABLED` independently controls whether
  the background worker starts.

### Database Migration

Alembic revision: `7b204988907e`

Apply migrations using:

```powershell
uv run alembic upgrade head
```
---

## Implementation Update — M19.4: Staging Secret Management

M19.4 introduces security and deployment configuration improvements.

### Secret Management

- Backend configuration supports Docker-mounted secrets.
- Frontend server-side secret loading supports environment variables and mounted secret files.
- Sensitive secret files are excluded from Git.
- Secret validation rejects empty and invalid values.
- Sensitive modules use explicit server-only boundaries.

### Deployment Configuration

- Updates the staging Docker Compose configuration.
- Updates Caddy reverse-proxy routing.
- Separates example environment configuration from actual secret values.
- Keeps the API, worker, frontend, PostgreSQL and Caddy services separate.

### Security Constraints

- Production credentials must not be committed.
- Frontend API credentials remain server-side.
- GitHub review publishing remains disabled unless explicitly configured.

### Verification

M19.4 was merged into main through PR #80.

Local Docker staging configuration and image builds were validated.

---

## Implementation Update — M20.3: GitHub Identity and Review History

M20.3 introduces authenticated GitHub user identity and requester-scoped review history.

### Authentication Architecture

- Next.js uses Auth.js with GitHub OAuth.
- Approved GitHub usernames are checked against a server-side allowlist.
- The authenticated session retains the GitHub numeric user ID and login.
- The frontend creates a short-lived signed identity assertion for the backend.
- The identity token uses HS256 with issuer `codeguard-frontend` and audience `codeguard-api`.
- Identity assertions expire after 120 seconds.
- The backend verifies the signature, issuer, audience, subject, issue time and expiration.
- The backend API key and identity-signing secret remain server-side.

### Analysis Ownership

The Analysis model stores:

- `requester_github_user_id`
- `requester_github_login`
- `trigger_source`

Supported trigger sources:

- `manual`
- `webhook`
- `system`
- `legacy`

Manual analyses require a verified requester identity.

Webhook, system and legacy analyses remain unowned.

### Review History

The backend exposes:

- `GET /api/v1/reviews/history`
- `GET /api/v1/reviews/history/{analysis_id}`

History retrieval is scoped to the authenticated GitHub numeric user ID.

A user cannot retrieve another user's analysis detail. Cross-user detail access returns HTTP 404.

The frontend provides:

- GitHub login.
- Protected dashboard access.
- Review history.
- Analysis detail and saved report display.

### Database Migration

Migration revision: `dca463238940`

The migration adds requester ownership fields, trigger-source constraints and a requester/creation-time index.

Existing analyses are retained as legacy records without requester ownership.

### Security and Testing

- Signed identity assertions are validated by the backend.
- Cross-user ownership is covered by PostgreSQL integration tests.
- Server-side secret and identity modules have explicit server-only boundaries.
- GitHub review publishing remains disabled in local staging.

### Verification

M20.3 was merged into main through PR #82.

The backend unit tests, PostgreSQL integration tests, frontend tests, Playwright tests, static checks and production frontend build passed.

Local staging authentication, review submission, history persistence and analysis detail were smoke-tested.


## Portfolio Delivery Decision — December 12, 2026

Public production hosting is not a requirement for the current portfolio acceptance target. The supported presentation and validation baseline is local Docker Compose, local PostgreSQL and the dedicated worker, the local Next.js frontend or local staging stack, and GitHub Actions CI. The production deployment milestone remains a documented future option, not an outstanding requirement that blocks portfolio completion. Do not describe the application as publicly hosted or production deployed.
