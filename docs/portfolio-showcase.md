
# CodeGuard — AI-Powered GitHub Pull Request Reviewer

## Project Overview

CodeGuard is a full-stack GitHub Pull Request reviewer designed to analyze code changes, detect selected security risks, validate findings against source evidence, and maintain review history.

The project combines deterministic Python static analysis with an optional AI provider architecture.

**Project status:** Locally deployed and demonstrated using Docker Compose. Public hosting is not required for this portfolio project.

## Application Screenshots

### 1. Developer Dashboard

![CodeGuard Dashboard](assets/portfolio/01-dashboard.png)

The authenticated developer workspace for submitting GitHub pull requests and inspecting analysis results.

### 2. Security Finding — PR #79

![Security Finding](assets/portfolio/02-security-finding.png)

Detected unsafe pickle deserialization.

- Rule: PY003
- Severity: High
- CWE: CWE-502
- Evidence: `pickle.loads(payload)`
- Includes source location and remediation guidance.

### 3. Zero-Finding Analysis — PR #72

![Zero Findings](assets/portfolio/03-zero-findings.png)

An analysis of four changed files that returned zero findings from the configured rules.

A zero-finding result does not guarantee that code is free from vulnerabilities.

### 4. Review History

![Review History](assets/portfolio/04-review-history.png)

Previously completed analyses with their status, file counts, and finding totals.

## Architecture

```mermaid
flowchart TD
    U[Developer] --> FE[Next.js Frontend]
    FE --> AUTH[GitHub OAuth / Auth.js]
    FE --> API[FastAPI Backend]
    API --> GH[GitHub API]
    API --> AST[Python AST Analyzer]
    AST --> RULES[Security Rules]
    RULES --> VALIDATE[Evidence Validation]
    VALIDATE --> REPORT[Review Report]
    REPORT --> DB[(PostgreSQL)]
    HOOK[GitHub Webhook] --> QUEUE[(PostgreSQL Job Queue)]
    QUEUE --> WORKER[Dedicated Worker]
    WORKER --> GH
    AI[Optional AI Provider] -. Optional .-> VALIDATE
```

## Core Engineering Components

| Component | Implementation |
|---|---|
| Frontend | Next.js, React, TypeScript |
| Backend | Python, FastAPI |
| Code analysis | Python AST |
| Security checks | Deterministic Python risk rules |
| AI integration | Optional provider abstraction |
| Authentication | Auth.js and GitHub OAuth |
| Identity | Signed frontend-to-backend assertions |
| Database | PostgreSQL |
| Background processing | Dedicated webhook worker |
| Containerization | Docker Compose |
| CI/CD validation | GitHub Actions |

## Demonstrated Test Scenarios

| Scenario | Pull request | Result |
|---|---|---|
| Unsafe pickle deserialization | #79 | 1 High-severity finding |
| Webhook worker changes | #72 | 4 files, 0 findings |

These are saved local staging analysis results. The temporary test pull requests are not intended to be merged.

## Security and Engineering Decisions

- Repository code is analyzed statically and is not executed by the analyzer.
- Findings include source evidence and remediation guidance.
- GitHub OAuth access is restricted using a server-side user allowlist.
- Backend requests use authenticated identity assertions.
- GitHub webhook signatures are verified.
- Review history is scoped to the authenticated GitHub identity.
- GitHub review publishing is disabled by default.
- AI provider usage is optional and disabled in the demonstrated environment.

## Current Limitations

- Static security checks currently target selected Python patterns.
- Detection does not guarantee the absence of vulnerabilities.
- Live OpenAI provider calls are not part of the demonstrated workflow.
- Public production hosting is not currently provided.

## Running the Project

See the root [README](../README.md) for prerequisites, local setup, Docker Compose instructions, testing and security guidance.

## Portfolio Demonstration

The screenshots in this document provide a static walkthrough of the actual application.

The application can also be demonstrated live during an interview using the local Docker Compose environment.
