
# CodeGuard Deployment Architecture

## 1. Objective

Prepare CodeGuard for a secure, reliable staging deployment
before production release.

## 2. Application Components

- Frontend: Next.js, React and TypeScript
- Backend: FastAPI
- Background processing: Dedicated webhook worker
- Database: PostgreSQL
- Containerization: Docker and Docker Compose
- Reverse proxy: Caddy or Nginx

## 3. Proposed Deployment Topology

Internet
  |
  v
HTTPS Reverse Proxy
  |
  v
Next.js Frontend
  |
  v
FastAPI Backend
  |
  +---- PostgreSQL
  |
  +---- Dedicated Webhook Worker

The frontend communicates with the backend through its
server-side API proxy.

The API, worker and database communicate through a private
Docker network.

Only the HTTPS reverse proxy should expose public application
ports.

## 4. Environment Separation

### Development
- Local Docker Compose
- Local PostgreSQL
- Local Next.js development server
- Local environment files

### Staging
- Production-like Docker images
- Separate database
- Separate secrets
- HTTPS
- Automated smoke tests

### Production
- Production environment variables
- Persistent database storage
- Database backups and recovery procedures
- HTTPS and restricted network access
- Logging and monitoring

## 5. Security Requirements

- Run containers as non-root wherever possible.
- Keep API credentials server-side.
- Never commit environment files.
- Keep PostgreSQL inaccessible from the public internet.
- Keep CODEGUARD_DEBUG=false in production.
- Keep AI provider disabled until separately approved.
- Keep review publishing disabled until separately approved.
- Use separate secrets for development, staging and production.

## 6. Deployment Validation

- Container image builds successfully.
- Database migrations complete successfully.
- API health endpoint responds.
- Frontend can reach the backend.
- Webhook worker starts successfully.
- Browser E2E tests pass.
- Logs and health checks are operational.
- Backup and recovery procedures are verified.

## 7. Deployment Strategy

Use Docker-based staging deployment first.

Production deployment will be approved only after
security, reliability and recovery checks are complete.


## 8. Service Communication and Network Design

### Public Access

Only the reverse proxy exposes public application ports:

- Port 80: HTTP to HTTPS redirection.
- Port 443: HTTPS application traffic.

The frontend, FastAPI API, webhook worker and PostgreSQL must not expose public host ports directly.

### Reverse Proxy Routing

The reverse proxy routes requests as follows:

- Application routes `/` go to `frontend:3000`.
- GitHub webhook requests at `/api/v1/webhooks/github` go directly to `api:8000`.
- Webhook routing must take precedence over the general frontend route.

The proxy must preserve the webhook request body and signature headers.

### Frontend-to-Backend Communication

The browser communicates with Next.js.

The Next.js server-side API route forwards review requests to FastAPI.

Production backend URL:

http://api:8000

The frontend must use the Docker service name rather than localhost when communicating inside the Docker network.

The frontend server-side CODEGUARD_API_KEY must match the backend CODEGUARD_API_KEY.

The API key must never be exposed through a NEXT_PUBLIC_ environment variable or browser response.

### Internal Services

- Frontend communicates with FastAPI through its server-side API proxy.
- API and worker communicate with PostgreSQL using the private Docker network.
- API and worker retain their required shared persistent data volume.
- PostgreSQL data is stored in a persistent volume.
- PostgreSQL is not exposed through public host ports.

### Worker Access

The webhook worker does not require public inbound HTTP access.

It consumes queued webhook jobs using the configured PostgreSQL queue backend.


## 9. Environment Configuration

Staging and production must use separate databases, credentials and secrets.

### Frontend

The following variables are configured inside the Next.js container:

- CODEGUARD_API_BASE_URL=http://api:8000
- CODEGUARD_API_KEY=<same secret used by the backend API>

The API key is server-side only.

### Backend API

Common configuration:

- CODEGUARD_DEBUG=false
- CODEGUARD_LOG_LEVEL=INFO
- CODEGUARD_AI_PROVIDER=disabled
- CODEGUARD_ENABLE_REVIEW_PUBLISHING=false
- CODEGUARD_WEBHOOK_JOB_QUEUE_BACKEND=postgres
- CODEGUARD_WEBHOOK_WORKER_ENABLED=false
- CODEGUARD_WEBHOOK_DATABASE_PATH=/data/webhook_deliveries.sqlite3

Required credentials:

- CODEGUARD_API_KEY
- CODEGUARD_GITHUB_TOKEN
- CODEGUARD_GITHUB_WEBHOOK_SECRET
- CODEGUARD_DATABASE_URL

The database URL must use the internal PostgreSQL service:

postgresql+psycopg://<user>:<password>@postgres:5432/<database>

### Webhook Worker

The worker uses the same PostgreSQL database and required shared data volume as the API.

Worker configuration:

- CODEGUARD_DEBUG=false
- CODEGUARD_LOG_LEVEL=INFO
- CODEGUARD_AI_PROVIDER=disabled
- CODEGUARD_ENABLE_REVIEW_PUBLISHING=false
- CODEGUARD_WEBHOOK_JOB_QUEUE_BACKEND=postgres
- CODEGUARD_WEBHOOK_WORKER_ENABLED=true
- CODEGUARD_WEBHOOK_DATABASE_PATH=/data/webhook_deliveries.sqlite3
- CODEGUARD_DATABASE_URL=<same database URL used by API>

The worker must have the credentials required by its production configuration.

### PostgreSQL Container

Configure the PostgreSQL image using deployment secrets:

- POSTGRES_DB
- POSTGRES_USER
- POSTGRES_PASSWORD

PostgreSQL must remain accessible only through the internal Docker network.

### Staging Environment

- CODEGUARD_ENVIRONMENT=staging
- CODEGUARD_DEBUG=false
- Use staging-specific API and GitHub credentials.
- Use a separate staging PostgreSQL database.
- Use a staging-specific frontend API key.

### Production Environment

- CODEGUARD_ENVIRONMENT=production
- CODEGUARD_DEBUG=false
- Use production-specific credentials.
- Use a separate production PostgreSQL database.
- Configure all required production secrets.

All secrets must be supplied through secure deployment environment configuration or a secrets manager.

Do not commit production or staging environment files.

Do not configure an OpenAI API key or enable review publishing during this milestone.

The API and worker currently share the backend Settings model.

Because production settings validation requires the API key, GitHub token and webhook secret, both containers must receive these required credentials.

Both containers must also use the same PostgreSQL database URL and the required shared persistent volume.

Do not expose these credentials through public endpoints or browser-side environment variables.

## 10. Database Migration and Recovery

### Database Migration

Database migrations must run before the API and worker begin processing production traffic.

Use Alembic to apply migrations:

alembic upgrade head

Verify the current migration revision after deployment.

### Database Backups

- Configure automated PostgreSQL backups.
- Retain backups according to a documented retention policy.
- Protect backups using access controls.
- Verify backup integrity.
- Test restoration into a separate environment.

### Recovery

Document the process to restore PostgreSQL data and restart application services after a failure.

## 11. Health Monitoring

### API

Use the existing health endpoint:

/health

The deployment must verify that the API is responding successfully.

### Worker

Define a worker health or heartbeat strategy.

Monitor worker process status, restart count, queue backlog and failed jobs.

### Database

Monitor PostgreSQL readiness, storage capacity and connection health.

## 12. Deployment Acceptance Criteria

A staging deployment is accepted only when:

- Frontend production container starts successfully.
- Backend API starts successfully.
- PostgreSQL is healthy.
- Database migrations complete successfully.
- Webhook worker starts and processes jobs.
- Frontend can submit a review through FastAPI.
- GitHub webhook endpoint is reachable through HTTPS.
- PostgreSQL is not publicly accessible.
- Browser E2E tests pass.
- Database backup and restoration are verified.
- Production credentials are not exposed in browser responses or Git.


## 13. Current Portfolio Deployment Decision

The current CodeGuard portfolio delivery target does not require public production hosting, a paid VPS, a public domain or a cloud subscription.

The expected deployment evidence is:

- Reproducible local Docker Compose execution for API, worker and PostgreSQL.
- Local Next.js frontend execution and the existing local staging Compose stack.
- GitHub Actions validation for backend, frontend, PostgreSQL integration and Docker startup.
- Documented local setup, environment configuration and safe shutdown procedures.

The public HTTPS topology described earlier in this document is a reference architecture for a separately approved future production release. It is not the current deployed topology. Do not claim public production availability, scheduled production backups or production monitoring unless those are independently configured and verified.
