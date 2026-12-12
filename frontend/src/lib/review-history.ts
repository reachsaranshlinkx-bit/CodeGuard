
export type ReviewHistoryStatus =
  | "queued"
  | "running"
  | "succeeded"
  | "partial"
  | "failed"
  | "cancelled";

export type ReviewSeverity =
  | "critical"
  | "high"
  | "medium"
  | "low"
  | "info";

export type ReviewConfidence = "low" | "medium" | "high";

export type ReviewHistoryItem = {
  analysis_id: string;
  owner: string;
  repo: string;
  pull_number: number;
  title: string;
  html_url: string;
  head_sha: string;
  status: ReviewHistoryStatus;
  files_analyzed: number;
  total_findings: number;
  created_at: string;
  completed_at: string | null;
};

export type ReviewHistoryPage = {
  items: ReviewHistoryItem[];
  total: number;
  limit: number;
  offset: number;
};

export type ReviewFinding = {
  fingerprint: string;
  rule_id: string;
  title: string;
  severity: ReviewSeverity;
  confidence: ReviewConfidence;
  message: string;
  description: string;
  file_path: string;
  line_number: number;
  cwe: string;
  evidence: string;
  remediation: string;
  references: string[];
};

export type ReviewHistoryReport = {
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
  severity_counts: Record<ReviewSeverity, number>;
  repository_context: null;
  ai_review_summary: string | null;
  ai_assessments: unknown[];
};

export type ReviewHistoryDetail = {
  item: ReviewHistoryItem;
  report: ReviewHistoryReport | null;
};

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const SEVERITIES: ReviewSeverity[] = [
  "critical",
  "high",
  "medium",
  "low",
  "info",
];

const STATUSES: ReviewHistoryStatus[] = [
  "queued",
  "running",
  "succeeded",
  "partial",
  "failed",
  "cancelled",
];

const CONFIDENCES: ReviewConfidence[] = [
  "low",
  "medium",
  "high",
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value)
  );
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

function isNonNegativeInteger(value: unknown): value is number {
  return (
    typeof value === "number" &&
    Number.isSafeInteger(value) &&
    value >= 0
  );
}

function isPositiveInteger(value: unknown): value is number {
  return (
    typeof value === "number" &&
    Number.isSafeInteger(value) &&
    value > 0
  );
}

function isTimestamp(value: unknown): value is string {
  return (
    typeof value === "string" &&
    Number.isFinite(Date.parse(value))
  );
}

function isGitHubPullRequestUrl(
  value: unknown,
  owner: unknown,
  repo: unknown,
  pullNumber: unknown,
): boolean {
  if (
    !isNonEmptyString(value) ||
    !isNonEmptyString(owner) ||
    !isNonEmptyString(repo) ||
    !isPositiveInteger(pullNumber)
  ) {
    return false;
  }

  try {
    const url = new URL(value);

    const expectedPath =
      `/${owner}/${repo}/pull/${pullNumber}`;

    return (
      url.protocol === "https:" &&
      url.hostname === "github.com" &&
      url.port === "" &&
      url.username === "" &&
      url.password === "" &&
      url.pathname.toLowerCase() ===
        expectedPath.toLowerCase() &&
      url.search === "" &&
      url.hash === ""
    );
  } catch {
    return false;
  }
}

export function isReviewHistoryItem(
  value: unknown,
): value is ReviewHistoryItem {
  if (!isRecord(value)) return false;

  return (
    typeof value.analysis_id === "string" &&
    UUID_PATTERN.test(value.analysis_id) &&
    isNonEmptyString(value.owner) &&
    isNonEmptyString(value.repo) &&
    isPositiveInteger(value.pull_number) &&
    isNonEmptyString(value.title) &&
    isGitHubPullRequestUrl(
      value.html_url,
      value.owner,
      value.repo,
      value.pull_number,
    ) &&
    isNonEmptyString(value.head_sha) &&
    typeof value.status === "string" &&
    STATUSES.includes(value.status as ReviewHistoryStatus) &&
    isNonNegativeInteger(value.files_analyzed) &&
    isNonNegativeInteger(value.total_findings) &&
    isTimestamp(value.created_at) &&
    (
      value.completed_at === null ||
      isTimestamp(value.completed_at)
    )
  );
}

export function isReviewHistoryPage(
  value: unknown,
): value is ReviewHistoryPage {
  if (!isRecord(value)) return false;

  return (
    Array.isArray(value.items) &&
    value.items.every(isReviewHistoryItem) &&
    isNonNegativeInteger(value.total) &&
    isPositiveInteger(value.limit) &&
    value.limit <= 100 &&
    isNonNegativeInteger(value.offset)
  );
}

function isReviewFinding(
  value: unknown,
): value is ReviewFinding {
  if (!isRecord(value)) return false;

  return (
    typeof value.fingerprint === "string" &&
    /^[0-9a-f]{64}$/.test(value.fingerprint) &&
    isNonEmptyString(value.rule_id) &&
    isNonEmptyString(value.title) &&
    typeof value.severity === "string" &&
    SEVERITIES.includes(value.severity as ReviewSeverity) &&
    typeof value.confidence === "string" &&
    CONFIDENCES.includes(value.confidence as ReviewConfidence) &&
    isNonEmptyString(value.message) &&
    isNonEmptyString(value.description) &&
    isNonEmptyString(value.file_path) &&
    isPositiveInteger(value.line_number) &&
    isNonEmptyString(value.cwe) &&
    isNonEmptyString(value.evidence) &&
    isNonEmptyString(value.remediation) &&
    Array.isArray(value.references) &&
    value.references.length > 0 &&
    value.references.every(isNonEmptyString)
  );
}

function isReviewHistoryReport(
  value: unknown,
): value is ReviewHistoryReport {
  if (!isRecord(value)) return false;

  const findings = value.findings;
  const counts = value.severity_counts;

  if (
    !isNonEmptyString(value.owner) ||
    !isNonEmptyString(value.repo) ||
    !isPositiveInteger(value.pull_number) ||
    !isNonEmptyString(value.title) ||
    !isGitHubPullRequestUrl(
      value.html_url,
      value.owner,
      value.repo,
      value.pull_number,
    ) ||
    !isNonEmptyString(value.head_sha) ||
    !Array.isArray(findings) ||
    !findings.every(isReviewFinding) ||
    !isNonNegativeInteger(value.files_analyzed) ||
    !Array.isArray(value.files_with_unavailable_mapping) ||
    !value.files_with_unavailable_mapping.every(isNonEmptyString) ||
    !isNonNegativeInteger(value.total_findings) ||
    value.total_findings !== findings.length ||
    value.repository_context !== null ||
    !(value.ai_review_summary === null ||
      typeof value.ai_review_summary === "string") ||
    !Array.isArray(value.ai_assessments) ||
    !isRecord(counts)
  ) {
    return false;
  }

  const expectedCounts: Record<ReviewSeverity, number> = {
    critical: 0,
    high: 0,
    medium: 0,
    low: 0,
    info: 0,
  };

  for (const finding of findings) {
    expectedCounts[finding.severity] += 1;
  }

  return SEVERITIES.every(
    (severity) =>
      isNonNegativeInteger(counts[severity]) &&
      counts[severity] === expectedCounts[severity],
  );
}

export function isReviewHistoryDetail(
  value: unknown,
): value is ReviewHistoryDetail {
  if (!isRecord(value) || !isReviewHistoryItem(value.item)) {
    return false;
  }

  if (value.report === null) return true;

  if (!isReviewHistoryReport(value.report)) return false;

  return (
    value.item.owner === value.report.owner &&
    value.item.repo === value.report.repo &&
    value.item.pull_number === value.report.pull_number
  );
}
