
"use client";

import { useState, type FormEvent } from "react";
import {
  Activity,
  ArrowUpRight,
  Bell,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  Clock3,
  Code2,
  Database,
  FileCode2,
  GitPullRequest,
  GitBranch,
  LayoutDashboard,
  LockKeyhole,
  Settings2,
  ShieldCheck,
  Sparkles,
  Zap,
} from "lucide-react";

type FormNotice = {
  kind: "success" | "error";
  message: string;
} | null;

export default function Home() {
  const [owner, setOwner] = useState("reachsaranshlinkx-bit");
  const [repo, setRepo] = useState("CodeGuard");
  const [pullNumber, setPullNumber] = useState("");
  const [notice, setNotice] = useState<FormNotice>(null);
  const [review, setReview] = useState<ReviewReport | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [apiError, setApiError] = useState<string | null>(null);
  function clearPreviousResult(): void {
    setNotice(null);
    setApiError(null);
    setReview(null);
  }
async function handleSubmit(event: FormEvent<HTMLFormElement>) {
  event.preventDefault();

  const parsedNumber = Number(pullNumber);

  if (
    !owner.trim() ||
    !repo.trim() ||
    !Number.isSafeInteger(parsedNumber) ||
    parsedNumber < 1
  ) {
    setNotice({
      kind: "error",
      message: "Enter a valid GitHub owner, repository and PR number.",
    });
    return;
  }

  clearPreviousResult();
  setApiError(null);
  setReview(null);
  setIsSubmitting(true);

  try {
    const response = await fetch("/api/reviews", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        owner: owner.trim(),
        repo: repo.trim(),
        pull_number: parsedNumber,
      }),
    });

    const payload: unknown = await response.json().catch(() => null);

    if (!response.ok) {
      throw new Error(getApiErrorMessage(payload));
    }

    if (!isReviewReport(payload)) {
      throw new Error("The backend returned an unexpected review response.");
    }

    setReview(payload);
  } catch (error) {
    setApiError(
      error instanceof Error
        ? error.message
        : "An unexpected review error occurred.",
    );
  } finally {
    setIsSubmitting(false);
  }
}

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#overview">
          <span className="brand-mark">
            <ShieldCheck size={23} />
          </span>
          <span className="brand-name">
            CodeGuard
            <small>DEVELOPER WORKSPACE</small>
          </span>
        </a>

        <div className="workspace-switcher">
          <div className="workspace-avatar">CG</div>
          <div className="workspace-info">
            <strong>Personal workspace</strong>
            <span>Local development</span>
          </div>
          <ChevronDown size={16} />
        </div>

        <div className="sidebar-group">
          <p className="sidebar-label">WORKSPACE</p>
          <a className="nav-item active" href="#overview">
            <LayoutDashboard size={18} />
            <span>Overview</span>
          </a>
          <a className="nav-item" href="#analyze">
            <GitPullRequest size={18} />
            <span>Analyze PR</span>
            <span className="nav-shortcut">NEW</span>
          </a>
          <div className="nav-item nav-disabled">
            <Clock3 size={18} />
            <span>Review history</span>
            <span className="coming-soon">SOON</span>
          </div>
          <div className="nav-item nav-disabled">
            <GitBranch size={18} />
            <span>Repositories</span>
            <span className="coming-soon">SOON</span>
          </div>
        </div>

        <div className="sidebar-group">
          <p className="sidebar-label">TOOLS</p>
          <div className="nav-item nav-disabled">
            <Activity size={18} />
            <span>Activity</span>
          </div>
          <div className="nav-item nav-disabled">
            <Settings2 size={18} />
            <span>Settings</span>
          </div>
        </div>

        <div className="sidebar-bottom">
          <div className="sidebar-help">
            <CircleHelp size={17} />
            <span>Documentation</span>
            <ArrowUpRight size={14} />
          </div>

          <div className="profile">
            <div className="profile-avatar">CG</div>
            <div>
              <strong>CodeGuard</strong>
              <span>Developer mode</span>
            </div>
            <Settings2 size={17} />
          </div>
        </div>
      </aside>

      <main className="main-area" id="overview">
        <header className="topbar">
          <div className="breadcrumb">
            <span>Workspace</span>
            <ChevronRight size={15} />
            <strong>Overview</strong>
          </div>

          <div className="topbar-actions">
            <div className="connection-status">
              <span className="status-dot connected" />
              Backend API connected
            </div>
            <button
              type="button"
              className="icon-button"
              aria-label="Notifications"
            >
              <Bell size={18} />
            </button>
          </div>
        </header>

        <div className="dashboard-content">
          <section className="welcome-section">
            <div>
              <div className="eyebrow">
                <Sparkles size={15} />
                CODEGUARD WORKSPACE
                <span className="preview-label">M17 PREVIEW</span>
              </div>

              <h1>
                Review code with
                <br />
                <span>confidence.</span>
              </h1>

              <p className="welcome-description">
                Understand pull request changes, uncover potential risks and
                get evidence-backed recommendations before merging.
              </p>
            </div>

            <div className="hero-symbol">
              <ShieldCheck size={80} strokeWidth={1.1} />
              <span className="hero-glow" />
            </div>
          </section>

          <section className="feature-grid">
            <article className="feature-card">
              <div className="feature-icon purple">
                <GitPullRequest size={20} />
              </div>
              <div>
                <span className="feature-title">PR intelligence</span>
                <strong>GitHub-first</strong>
                <p>Analyze repository pull requests.</p>
              </div>
              <ArrowUpRight className="feature-arrow" size={16} />
            </article>

            <article className="feature-card">
              <div className="feature-icon blue">
                <Code2 size={20} />
              </div>
              <div>
                <span className="feature-title">Code understanding</span>
                <strong>Python AST</strong>
                <p>Inspect changes and affected symbols.</p>
              </div>
              <ArrowUpRight className="feature-arrow" size={16} />
            </article>

            <article className="feature-card">
              <div className="feature-icon green">
                <ShieldCheck size={20} />
              </div>
              <div>
                <span className="feature-title">Finding validation</span>
                <strong>Evidence-first</strong>
                <p>Ground findings in actual code.</p>
              </div>
              <ArrowUpRight className="feature-arrow" size={16} />
            </article>
          </section>

          <section className="primary-grid">
            <article className="panel analysis-panel" id="analyze">
              <div className="panel-header">
                <div>
                  <div className="panel-kicker">
                    <Zap size={14} />
                    START A REVIEW
                  </div>
                  <h2>Analyze a pull request</h2>
                  <p>
                    Enter a GitHub repository and pull request to prepare a
                    CodeGuard analysis.
                  </p>
                </div>

                <div className="panel-header-icon">
                  <GitPullRequest size={22} />
                </div>
              </div>

              <form onSubmit={handleSubmit} className="analysis-form">
                <div className="field-group">
                  <label htmlFor="owner">GitHub owner</label>
                  <div className="input-wrapper">
                    <GitBranch size={17} />
                    <input
                      id="owner"
                      type="text"
                      value={owner}
                      onChange={(event) => {
                        setOwner(event.target.value);
                        clearPreviousResult();
                      }}
                      placeholder="e.g. octocat"
                      required
                    />
                  </div>
                </div>

                <div className="field-group">
                  <label htmlFor="repo">Repository name</label>
                  <div className="input-wrapper">
                    <Code2 size={17} />
                    <input
                      id="repo"
                      type="text"
                      value={repo}
                      onChange={(event) => {
                        setRepo(event.target.value);
                        clearPreviousResult();
                      }}
                      placeholder="e.g. hello-world"
                      required
                    />
                  </div>
                </div>

                <div className="field-group">
                  <label htmlFor="pullNumber">Pull request number</label>
                  <div className="input-wrapper">
                    <GitPullRequest size={17} />
                    <input
                      id="pullNumber"
                      type="number"
                      min="1"
                      step="1"
                      value={pullNumber}
                      onChange={(event) => {
                        setPullNumber(event.target.value);
                        clearPreviousResult();
                      }}
                      placeholder="Enter PR number"
                      required
                    />
                  </div>
                </div>

                <div className="form-footer">
                  <div className="form-security">
                    <LockKeyhole size={15} />
                    API key stays server-side. Review publishing remains disabled.
                  </div>

                  <button
                    type="submit"
                    className="primary-button"
                    disabled={isSubmitting}
                    aria-busy={isSubmitting}
                  >
                    {isSubmitting ? "Analyzing..." : "Analyze pull request"}
                    <ArrowUpRight size={17} />
                  </button>
                </div>

                {notice && (
                  <div
                    className={`form-notice ${notice.kind}`}
                    role="status"
                    aria-live="polite"
                  >
                    {notice.kind === "success" ? (
                      <CheckCircle2 size={17} />
                    ) : (
                      <CircleHelp size={17} />
                    )}
                    <span>{notice.message}</span>
                  </div>
                )}
              </form>
            </article>

            <article className="panel pipeline-panel">
              <div className="panel-kicker">
                <Activity size={14} />
                REVIEW WORKFLOW
              </div>
              <h2>How CodeGuard works</h2>
              <p className="pipeline-description">
                A structured process designed to keep review findings grounded
                in evidence.
              </p>

              <div className="pipeline-list">
                <div className="pipeline-item">
                  <div className="pipeline-icon">
                    <GitBranch size={18} />
                  </div>
                  <div className="pipeline-copy">
                    <strong>Retrieve pull request</strong>
                    <span>Metadata, changed files and diffs</span>
                  </div>
                  <span className="step-number">01</span>
                </div>

                <div className="pipeline-connector" />

                <div className="pipeline-item">
                  <div className="pipeline-icon">
                    <FileCode2 size={18} />
                  </div>
                  <div className="pipeline-copy">
                    <strong>Analyze code changes</strong>
                    <span>AST analysis and repository context</span>
                  </div>
                  <span className="step-number">02</span>
                </div>

                <div className="pipeline-connector" />

                <div className="pipeline-item">
                  <div className="pipeline-icon">
                    <ShieldCheck size={18} />
                  </div>
                  <div className="pipeline-copy">
                    <strong>Validate findings</strong>
                    <span>Evidence, severity and recommendations</span>
                  </div>
                  <span className="step-number">03</span>
                </div>
              </div>

              <div className="pipeline-note">
                <LockKeyhole size={16} />
                Human approval remains required before publishing reviews.
              </div>
            </article>
          </section>

          {apiError && (
            <div className="report-error" role="alert">
              <CircleHelp size={18} />
              <span>{apiError}</span>
            </div>
          )}

          {review && (
            <section className="panel report-panel" aria-live="polite">
              <div className="report-heading">
                <div>
                  <div className="panel-kicker">
                    <ShieldCheck size={15} />
                    REVIEW REPORT
                  </div>
                  <h2>{review.title}</h2>
                  <p>
                    {review.owner}/{review.repo} · PR #{review.pull_number}
                  </p>
                </div>

                <a
                  href={review.html_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="report-link"
                >
                  View GitHub PR
                  <ArrowUpRight size={15} />
                </a>
              </div>

              <div className="report-summary">
                <div>
                  <span>Files analyzed</span>
                  <strong>{review.files_analyzed}</strong>
                </div>
                <div>
                  <span>Total findings</span>
                  <strong>{review.total_findings}</strong>
                </div>
                <div>
                  <span>Head commit</span>
                  <strong>{review.head_sha.slice(0, 7)}</strong>
                </div>
              </div>

              <h3 className="report-section-title">Severity breakdown</h3>

              <div className="severity-grid">
                {severityLevels.map(({ key, label }) => (
                  <div className={`severity-card severity-${key}`} key={key}>
                    <span>{label}</span>
                    <strong>{review.severity_counts[key]}</strong>
                  </div>
                ))}
              </div>

              {review.files_analyzed === 0 ? (
                <div className="report-warning">
                  <strong>No eligible Python files were analyzed.</strong>
                  <p>
                    The current analyzer focuses on changed Python files.
                    This report has no code-analysis coverage, so zero findings
                    must not be interpreted as proof that the pull request is safe.
                  </p>
                </div>
              ) : review.findings.length === 0 ? (
                <div className="report-empty">
                  <CheckCircle2 size={21} />
                  <div>
                    <strong>No findings returned by the current rules.</strong>
                    <p>
                      Analysis completed across {review.files_analyzed} files.
                      This does not guarantee the absence of vulnerabilities.
                    </p>
                  </div>
                </div>
              ) : (
                <div className="finding-list">
                  <h3 className="report-section-title">Detected findings</h3>

                  {review.findings.map((finding) => (
                    <article
                      className="finding-card"
                      key={finding.fingerprint}
                    >
                      <div className="finding-header">
                        <span className={`finding-badge severity-${finding.severity}`}>
                          {finding.severity.toUpperCase()}
                        </span>
                        <span className="finding-confidence">
                          {finding.confidence} confidence
                        </span>
                      </div>

                      <h4>{finding.title}</h4>
                      <p>{finding.message}</p>

                      <div className="finding-location">
                        {finding.file_path}:{finding.line_number} · {finding.cwe}
                      </div>

                      <div className="finding-detail">
                        <strong>Description</strong>
                        <p>{finding.description}</p>
                      </div>

                      <div className="finding-detail">
                        <strong>Evidence</strong>
                        <pre><code>{finding.evidence}</code></pre>
                      </div>

                      <div className="finding-detail">
                        <strong>Recommended remediation</strong>
                        <p>{finding.remediation}</p>
                      </div>
                    </article>
                  ))}
                </div>
              )}

              {review.ai_review_summary && (
                <div className="finding-detail ai-summary">
                  <strong>AI review summary</strong>
                  <p>{review.ai_review_summary}</p>
                </div>
              )}
            </section>
          )}

          <section className="bottom-grid">
            <article className="panel empty-panel">
              <div className="bottom-panel-header">
                <div>
                  <h2>Recent analyses</h2>
                  <p>Past review runs are not stored yet.</p>
                </div>
                <span className="section-tag">HISTORY</span>
              </div>

              <div className="empty-state">
                <div className="empty-icon">
                  <FileCode2 size={25} />
                </div>
                <strong>No saved review history</strong>
                <span>
                  The current report is displayed above. Historical reports are not persisted yet.
                </span>
                <a href="#analyze">
                  Start with a pull request
                  <ArrowUpRight size={15} />
                </a>
              </div>
            </article>

            <article className="panel system-panel">
              <div className="bottom-panel-header">
                <div>
                  <h2>System overview</h2>
                  <p>Local development environment</p>
                </div>
                <span className="section-tag">STATUS</span>
              </div>

              <div className="system-row">
                <div className="system-row-icon">
                  <Database size={17} />
                </div>
                <div>
                  <strong>Backend API</strong>
                  <span>Server-side API route responding</span>
                </div>
                <span className="system-pending">CONNECTED</span>
              </div>

              <div className="system-row">
                <div className="system-row-icon">
                  <ShieldCheck size={17} />
                </div>
                <div>
                  <strong>Review publishing</strong>
                  <span>Human-controlled and disabled</span>
                </div>
                <span className="system-safe">DISABLED</span>
              </div>

              <div className="system-row">
                <div className="system-row-icon">
                  <Sparkles size={17} />
                </div>
                <div>
                  <strong>AI provider</strong>
                  <span>Provider configuration not enabled</span>
                </div>
                <span className="system-safe">DISABLED</span>
              </div>
            </article>
          </section>

          <footer className="dashboard-footer">
            <span>CodeGuard · Developer workspace</span>
            <span>
              <span className="footer-dot" />
              Frontend foundation
            </span>
          </footer>
        </div>
      </main>
    </div>
  );
}


type Severity = "critical" | "high" | "medium" | "low" | "info";

type ReviewFinding = {
  fingerprint: string;
  rule_id: string;
  title: string;
  severity: Severity;
  confidence: "low" | "medium" | "high";
  message: string;
  description: string;
  file_path: string;
  line_number: number;
  cwe: string;
  evidence: string;
  remediation: string;
  references: string[];
};

type ReviewReport = {
  owner: string;
  repo: string;
  pull_number: number;
  title: string;
  html_url: string;
  head_sha: string;
  findings: ReviewFinding[];
  files_analyzed: number;
  files_with_unavailable_mapping: string[];
  total_findings: number;
  severity_counts: Record<Severity, number>;
  ai_review_summary: string | null;
};

const severityLevels: { key: Severity; label: string }[] = [
  { key: "critical", label: "Critical" },
  { key: "high", label: "High" },
  { key: "medium", label: "Medium" },
  { key: "low", label: "Low" },
  { key: "info", label: "Info" },
];

function getApiErrorMessage(payload: unknown): string {
  if (typeof payload === "object" && payload !== null) {
    const detail = (payload as Record<string, unknown>).detail;

    if (typeof detail === "string") {
      return detail;
    }

    if (Array.isArray(detail)) {
      return detail
        .map((item) => {
          if (
            typeof item === "object" &&
            item !== null &&
            "msg" in item &&
            typeof item.msg === "string"
          ) {
            return item.msg;
          }
          return "";
        })
        .filter(Boolean)
        .join("; ");
    }
  }

  return "The CodeGuard review request failed.";
}


function isRecord(value: unknown): value is Record<string, unknown> {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value)
  );
}

function isReviewFinding(value: unknown): value is ReviewFinding {
  if (!isRecord(value)) return false;

  const validSeverity = severityLevels.some(
    ({ key }) => key === value.severity,
  );

  return (
    typeof value.fingerprint === "string" &&
    /^[0-9a-f]{64}$/.test(value.fingerprint) &&
    typeof value.rule_id === "string" &&
    typeof value.title === "string" &&
    validSeverity &&
    ["low", "medium", "high"].includes(String(value.confidence)) &&
    typeof value.message === "string" &&
    typeof value.description === "string" &&
    typeof value.file_path === "string" &&
    Number.isSafeInteger(value.line_number) &&
    Number(value.line_number) > 0 &&
    typeof value.cwe === "string" &&
    typeof value.evidence === "string" &&
    typeof value.remediation === "string" &&
    Array.isArray(value.references) &&
    value.references.every((item) => typeof item === "string")
  );
}

function isReviewReport(value: unknown): value is ReviewReport {
  if (!isRecord(value)) return false;

  const findings = value.findings;
  const counts = value.severity_counts;

  if (
    typeof value.owner !== "string" ||
    typeof value.repo !== "string" ||
    !Number.isSafeInteger(value.pull_number) ||
    Number(value.pull_number) < 1 ||
    typeof value.title !== "string" ||
    typeof value.html_url !== "string" ||
    typeof value.head_sha !== "string" ||
    !Number.isSafeInteger(value.files_analyzed) ||
    Number(value.files_analyzed) < 0 ||
    !Number.isSafeInteger(value.total_findings) ||
    !Array.isArray(findings) ||
    !findings.every(isReviewFinding) ||
    !Array.isArray(value.files_with_unavailable_mapping) ||
    !value.files_with_unavailable_mapping.every(
      (item) => typeof item === "string",
    ) ||
    !(value.ai_review_summary === null ||
      typeof value.ai_review_summary === "string") ||
    !isRecord(counts)
  ) {
    return false;
  }

  const expectedCounts: Record<Severity, number> = {
    critical: 0,
    high: 0,
    medium: 0,
    low: 0,
    info: 0,
  };

  for (const finding of findings) {
    expectedCounts[finding.severity] += 1;
  }

  return (
    value.total_findings === findings.length &&
    severityLevels.every(
      ({ key }) =>
        Number.isSafeInteger(counts[key]) &&
        counts[key] === expectedCounts[key],
    )
  );
}
