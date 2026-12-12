# CodeGuard — Portfolio Demo and Evidence Checklist

This document is a preparation guide for capturing genuine application evidence and presenting the current implementation. It does not claim that screenshots, live AI calls or public deployment exist until they have been captured or verified.

## 1. Manual screenshot checklist

Run the local application and capture the real UI yourself. Use a clean browser window and avoid showing tokens, environment files, browser developer tools with sensitive headers, or personal data.

- [ ] GitHub login page.
- [ ] Authenticated CodeGuard dashboard showing the signed-in GitHub account.
- [ ] PR review submission form with a public test repository and PR number.
- [ ] Completed review report showing files analyzed, severity summary and risk information.
- [ ] A finding expanded to show its source evidence, line reference and suggested remediation.
- [ ] Review history list showing a saved analysis.
- [ ] Review history detail showing the persisted report.
- [ ] Optional: a webhook queue or API health view, only if captured from a real running environment.

Save original images in a local portfolio folder outside the Git repository first. Review them for secrets and personal information before deciding whether to add selected screenshots to the repository.

## 2. Suggested 3–5 minute demonstration

### 0:00–0:30 — Problem and product

"CodeGuard is an AI-powered GitHub pull request reviewer. It retrieves a pull request, analyzes changed Python code, checks selected security patterns and produces a review report supported by source evidence."

### 0:30–1:00 — Authentication and dashboard

Open the actual local app, sign in using the approved GitHub OAuth account and show the dashboard. Explain that the frontend uses Auth.js and a server-side allowlist.

### 1:00–1:45 — Submit a pull request

Enter a repository owner, repository name and PR number. Use a pull request that is safe to analyze and available to the configured GitHub token. Start the analysis and show the real response.

PR #79 is an existing test-only example that adds an intentionally unsafe `pickle.loads` call to exercise rule `PY003` / CWE-502. It is explicitly marked as a temporary test PR and must **not** be merged. Use it only as an analysis target while it remains available.

### 1:45–2:45 — Explain the findings

Open a finding and explain:
- The rule and severity reported by the application.
- The source file and line evidence.
- Why the pattern may be risky.
- The suggested remediation and recommended validation.
- Which parts are deterministic static-analysis output versus optional AI-generated candidates.

Do not describe a potential AI candidate as a confirmed vulnerability unless the application has verified it.

### 2:45–3:30 — Show saved history

Open review history, select a saved analysis and show the persisted report. Explain that the backend scopes manual analysis history to the verified GitHub numeric user ID.

### 3:30–4:30 — Explain the engineering

Briefly describe the FastAPI backend, Python AST analyzer, GitHub client, PostgreSQL persistence, webhook queue and dedicated worker, Next.js server-side proxy, and GitHub Actions test pipeline.

Be explicit that the AI provider and GitHub review publishing are disabled by default in local configuration. The demo is local; public production deployment is not claimed.

## 3. Resume project entry

**CodeGuard — AI-Powered GitHub Pull Request Reviewer**

- Built a full-stack GitHub PR analysis application using FastAPI, Python AST, Next.js, TypeScript and PostgreSQL.
- Implemented deterministic Python security checks for dynamic execution, risky command execution, unsafe pickle deserialization and unsafe YAML loading, with source evidence and line-aware findings.
- Developed a provider-based AI review pipeline with structured output contracts and independent evidence validation; OpenAI integration is optional and disabled by default.
- Implemented GitHub OAuth authentication, server-side user allowlisting, signed frontend-to-backend identity assertions and requester-scoped review history.
- Added HMAC-verified GitHub webhook ingestion, a PostgreSQL-backed job queue, a dedicated worker and Docker Compose service isolation.
- Added automated backend, PostgreSQL integration, frontend and Playwright checks through GitHub Actions.

Use only bullets that you can explain and demonstrate. Adjust the wording if a particular capability has not been personally verified in your local environment.

## 4. Interview topics to prepare

Be ready to explain:

1. Why use Python AST and deterministic rules before relying on an LLM?
2. How does CodeGuard map a finding to changed source lines?
3. How are AI candidate findings distinguished from validated findings?
4. How does the frontend authenticate the GitHub user and pass identity to FastAPI?
5. Why is the identity token short-lived and signed?
6. How are webhook delivery IDs used to prevent duplicate processing?
7. How does the PostgreSQL queue claim jobs safely when multiple workers are active?
8. How does the worker recover from expired processing leases?
9. Which data is stored in PostgreSQL versus SQLite?
10. How do you test the real workflow without making paid AI calls or publishing GitHub reviews?

## 5. Honest project status to state

- Local Docker Compose and GitHub Actions CI are implemented.
- Local staging has been used for integration validation.
- Public production hosting is not part of the current portfolio acceptance criteria.
- OpenAI provider integration is implemented, but live external provider usage is opt-in and not part of default CI/local smoke tests.
- GitHub review publishing remains disabled by default.
- Backup scripts can create and optionally upload backups to S3; do not claim a scheduled backup service is running unless you configure and verify one.
