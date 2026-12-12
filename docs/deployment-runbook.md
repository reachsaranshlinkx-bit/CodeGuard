
# CodeGuard Deployment Runbook

## 1. Purpose

This document describes how to operate the CodeGuard local staging
environment using Docker Compose.

The staging environment is separate from the development Compose stack.

The current configuration uses local-only dummy credentials and HTTP.
It must not be exposed to the public internet.

For the current portfolio target, local Docker Compose is the required deployment mode. Public hosting, a paid VPS, a public domain and a cloud subscription are not required. This runbook is for local staging and integration validation only.

## 2. Application Services

| Service | Responsibility |
|---|---|
| Caddy | Reverse proxy |
| Frontend | Next.js application |
| API | FastAPI application |
| Worker | Background webhook processing |
| PostgreSQL | Persistent application database |
| Migrate | One-time Alembic migration task |

## 3. Prerequisites

- Docker Desktop is running.
- Staging environment files exist under `deploy/staging/`.
- Staging Compose configuration is valid.
- Required Docker images can be built or pulled.

Never commit local environment files.

## 4. Start the Staging Environment

From the CodeGuard repository root:

```powershell
docker compose `
  -p codeguard-staging `
  --env-file .\deploy\staging\compose.env `
  -f .\docker-compose.staging.yml `
  up -d --build
```

Database migrations must complete successfully before the API starts.

The worker starts only after the API becomes healthy.

Caddy starts after the frontend and API become healthy.

## 5. Check Service Status

```powershell
docker compose `
  -p codeguard-staging `
  --env-file .\deploy\staging\compose.env `
  -f .\docker-compose.staging.yml `
  ps -a
```

Expected states:

- PostgreSQL: healthy
- Migration task: exited with code 0
- API: healthy
- Frontend: healthy
- Worker: running
- Caddy: running

## 6. Access the Staging Dashboard

Local staging URL:

http://localhost:8080

Check the homepage:

```powershell
(Invoke-WebRequest `
  -Uri "http://localhost:8080" `
  -UseBasicParsing).StatusCode
```

Expected response: HTTP 200.

## 7. Verify Backend Connectivity

The API health endpoint:

http://api:8000/health

This URL is intended for internal Docker networking.

Test it from the frontend container:

```powershell
docker compose `
  -p codeguard-staging `
  --env-file .\deploy\staging\compose.env `
  -f .\docker-compose.staging.yml `
  exec -T frontend node -e "fetch('http://api:8000/health').then(async r => { console.log(r.status); console.log(await r.text()); if (!r.ok) process.exit(1); }).catch(e => { console.error(e); process.exit(1); })"
```

## 8. Run Database Migrations

The migration service runs during startup.

To apply migrations explicitly:

```powershell
docker compose `
  -p codeguard-staging `
  --env-file .\deploy\staging\compose.env `
  -f .\docker-compose.staging.yml `
  run --rm migrate
```

Check the current migration revision:

```powershell
docker compose `
  -p codeguard-staging `
  --env-file .\deploy\staging\compose.env `
  -f .\docker-compose.staging.yml `
  exec -T postgres `
  psql -U codeguard_staging `
  -d codeguard_staging `
  -tAc "SELECT version_num FROM alembic_version;"
```

## 9. Inspect Logs

```powershell
docker compose `
  -p codeguard-staging `
  --env-file .\deploy\staging\compose.env `
  -f .\docker-compose.staging.yml `
  logs --tail 100
```

Inspect an individual service:

```powershell
docker compose `
  -p codeguard-staging `
  --env-file .\deploy\staging\compose.env `
  -f .\docker-compose.staging.yml `
  logs --tail 100 api
```

Available service names:

- postgres
- migrate
- api
- worker
- frontend
- caddy

## 10. Restart Services

Restart the frontend:

```powershell
docker compose `
  -p codeguard-staging `
  --env-file .\deploy\staging\compose.env `
  -f .\docker-compose.staging.yml `
  restart frontend
```

Replace `frontend` with the relevant service name when restarting another service.

## 11. Stop the Staging Environment

```powershell
docker compose `
  -p codeguard-staging `
  --env-file .\deploy\staging\compose.env `
  -f .\docker-compose.staging.yml `
  down
```

This stops and removes the staging containers and networks.

Persistent volumes are retained.

Do not use `down --volumes` unless intentionally deleting staging database and runtime data.

## 12. Database Backup and Recovery

PostgreSQL data is stored in the persistent volume:

staging-postgres-data

The API and worker also share persistent SQLite operational state in:

staging-runtime-data

A complete backup strategy must protect both stores.

The repository includes backup creation and optional S3 upload scripts. They are operator-run utilities; this local staging Compose stack does not schedule them. Configure off-site backups and test restoration only if a separate public production deployment is approved.

Backup and restore procedures must be tested in an isolated environment
before being used for production recovery.

## 13. Security Requirements

- Never commit staging or production environment files.
- Never expose PostgreSQL publicly.
- Never expose FastAPI directly through public host ports.
- Only the reverse proxy exposes public application ports.
- Keep API keys server-side.
- Use different secrets for development, staging and production.
- Keep AI provider integration disabled.
- Keep review publishing disabled.
- Use HTTPS for public staging and production deployments.

## 14. Current Staging Limitations

The current local staging configuration:

- Uses HTTP rather than public HTTPS.
- Uses placeholder credentials.
- Uses local Docker volumes.
- Does not have automated off-site backups.
- Does not yet have production monitoring and alerting.

It is for local integration testing only.

## 15. Optional Public Production Acceptance (outside current portfolio scope)

Production deployment requires:

- Real domain and HTTPS configuration.
- Secure deployment secrets.
- Verified PostgreSQL and runtime data backups.
- Tested database restoration.
- Worker health monitoring.
- Container and application monitoring.
- CI/CD deployment validation.
- Successful staging smoke and browser tests.
