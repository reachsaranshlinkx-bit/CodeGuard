
import { describe, expect, it } from "vitest";

import {
  isReviewHistoryDetail,
  isReviewHistoryItem,
  isReviewHistoryPage,
} from "./review-history";

const ANALYSIS_ID = "0c951cfe-6f04-4f7e-807a-22d992e15c02";

function makeItem() {
  return {
    analysis_id: ANALYSIS_ID,
    owner: "octocat",
    repo: "CodeGuard",
    pull_number: 79,
    title: "Security smoke test",
    html_url: "https://github.com/octocat/CodeGuard/pull/79",
    head_sha: "abc123",
    status: "succeeded",
    files_analyzed: 1,
    total_findings: 1,
    created_at: "2026-12-08T12:00:00Z",
    completed_at: "2026-12-08T12:01:00Z",
  };
}

function makeReport() {
  return {
    owner: "octocat",
    repo: "CodeGuard",
    pull_number: 79,
    title: "Security smoke test",
    html_url: "https://github.com/octocat/CodeGuard/pull/79",
    head_sha: "abc123",
    findings: [
      {
        fingerprint: "a".repeat(64),
        rule_id: "PY003",
        title: "Unsafe deserialization",
        severity: "high",
        confidence: "medium",
        message: "Unsafe pickle deserialization.",
        description: "Untrusted pickle data can execute code.",
        file_path: "examples/pr_analysis_smoke.py",
        line_number: 6,
        cwe: "CWE-502",
        evidence: "pickle.loads(payload)",
        remediation: "Use a safer serialization format.",
        references: [
          "https://cwe.mitre.org/data/definitions/502.html",
        ],
      },
    ],
    files_analyzed: 1,
    files_with_unavailable_mapping: [],
    total_findings: 1,
    severity_counts: {
      critical: 0,
      high: 1,
      medium: 0,
      low: 0,
      info: 0,
    },
    repository_context: null,
    ai_review_summary: null,
    ai_assessments: [],
  };
}

describe("Review history response validation", () => {
  it("accepts a valid history item", () => {
    expect(isReviewHistoryItem(makeItem())).toBe(true);
  });

  it.each([
    [
      "an external hostname",
      "https://evil.example/octocat/CodeGuard/pull/79",
    ],
    [
      "HTTP instead of HTTPS",
      "http://github.com/octocat/CodeGuard/pull/79",
    ],
    [
      "a different pull request",
      "https://github.com/octocat/CodeGuard/pull/80",
    ],
    [
      "embedded credentials",
      "https://user:password@github.com/octocat/CodeGuard/pull/79",
    ],
    [
      "a GitHub lookalike hostname",
      "https://github.com.evil.example/octocat/CodeGuard/pull/79",
    ],
  ])("rejects a PR URL containing %s", (_reason, htmlUrl) => {
    expect(
      isReviewHistoryItem({
        ...makeItem(),
        html_url: htmlUrl,
      }),
    ).toBe(false);
  });

  it("rejects a report containing an external PR URL", () => {
    expect(
      isReviewHistoryDetail({
        item: makeItem(),
        report: {
          ...makeReport(),
          html_url: "https://evil.example/octocat/CodeGuard/pull/79",
        },
      }),
    ).toBe(false);
  });

  it("rejects an invalid analysis UUID", () => {
    expect(
      isReviewHistoryItem({
        ...makeItem(),
        analysis_id: "invalid",
      }),
    ).toBe(false);
  });

  it("rejects an unsupported status", () => {
    expect(
      isReviewHistoryItem({
        ...makeItem(),
        status: "unknown",
      }),
    ).toBe(false);
  });

  it("accepts a valid history page", () => {
    expect(
      isReviewHistoryPage({
        items: [makeItem()],
        total: 1,
        limit: 20,
        offset: 0,
      }),
    ).toBe(true);
  });

  it("rejects a history page with invalid items", () => {
    expect(
      isReviewHistoryPage({
        items: [{ invalid: true }],
        total: 1,
        limit: 20,
        offset: 0,
      }),
    ).toBe(false);
  });

  it("rejects an invalid pagination limit", () => {
    expect(
      isReviewHistoryPage({
        items: [],
        total: 0,
        limit: 101,
        offset: 0,
      }),
    ).toBe(false);
  });

  it("accepts a completed analysis with a report", () => {
    expect(
      isReviewHistoryDetail({
        item: makeItem(),
        report: makeReport(),
      }),
    ).toBe(true);
  });

  it("accepts an incomplete analysis without a report", () => {
    expect(
      isReviewHistoryDetail({
        item: {
          ...makeItem(),
          status: "failed",
          total_findings: 0,
          completed_at: null,
        },
        report: null,
      }),
    ).toBe(true);
  });

  it("rejects a report whose finding count is inconsistent", () => {
    expect(
      isReviewHistoryDetail({
        item: makeItem(),
        report: {
          ...makeReport(),
          total_findings: 2,
        },
      }),
    ).toBe(false);
  });

  it("rejects a report belonging to a different pull request", () => {
    expect(
      isReviewHistoryDetail({
        item: makeItem(),
        report: {
          ...makeReport(),
          pull_number: 80,
        },
      }),
    ).toBe(false);
  });
});
