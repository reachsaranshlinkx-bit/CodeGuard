
import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import {
  cleanup,
  render,
  screen,
} from "@testing-library/react";

import userEvent from "@testing-library/user-event";

import ReviewHistory from "./review-history";

const ANALYSIS_ID =
  "0c951cfe-6f04-4f7e-807a-22d992e15c02";

function makeItem(
  pullNumber = 79,
  analysisId = ANALYSIS_ID,
) {
  return {
    analysis_id: analysisId,
    owner: "octocat",
    repo: "CodeGuard",
    pull_number: pullNumber,
    title: "Security smoke test",
    html_url:
      `https://github.com/octocat/CodeGuard/pull/${pullNumber}`,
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
        message: "Unsafe pickle deserialization detected.",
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

function jsonResponse(
  payload: unknown,
  status = 200,
): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "Content-Type": "application/json",
    },
  });
}

describe("ReviewHistory component", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("loads history and displays a saved report", async () => {
    const user = userEvent.setup();

    fetchMock.mockImplementation(
      async (input: RequestInfo | URL) => {
        const url = String(input);

        if (url.includes("/detail?")) {
          return jsonResponse({
            item: makeItem(),
            report: makeReport(),
          });
        }

        return jsonResponse({
          items: [makeItem()],
          total: 1,
          limit: 10,
          offset: 0,
        });
      },
    );

    render(<ReviewHistory />);

    expect(
      await screen.findByText("Security smoke test"),
    ).toBeInTheDocument();

    expect(
      screen.getByText(/octocat\/CodeGuard/),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: /octocat\/CodeGuard/,
      }),
    );

    expect(
      await screen.findByText("Unsafe deserialization"),
    ).toBeInTheDocument();

    expect(
      screen.getByText("pickle.loads(payload)"),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Use a safer serialization format."),
    ).toBeInTheDocument();
  });

  it("displays an empty state when no history exists", async () => {
    fetchMock.mockResolvedValue(
      jsonResponse({
        items: [],
        total: 0,
        limit: 10,
        offset: 0,
      }),
    );

    render(<ReviewHistory />);

    expect(
      await screen.findByText("No saved analyses yet"),
    ).toBeInTheDocument();
  });

  it("displays an error and allows history retry", async () => {
    const user = userEvent.setup();

    fetchMock
      .mockRejectedValueOnce(new Error("Connection refused"))
      .mockResolvedValueOnce(
        jsonResponse({
          items: [],
          total: 0,
          limit: 10,
          offset: 0,
        }),
      );

    render(<ReviewHistory />);

    expect(
      await screen.findByRole("alert"),
    ).toHaveTextContent("Connection refused");

    await user.click(
      screen.getByRole("button", {
        name: /retry/i,
      }),
    );

    expect(
      await screen.findByText("No saved analyses yet"),
    ).toBeInTheDocument();

    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("loads additional history pages", async () => {
    const user = userEvent.setup();

    const firstPageItems = Array.from(
      { length: 10 },
      (_, index) =>
        makeItem(
          79 + index,
          `00000000-0000-4000-8000-${String(index + 1).padStart(12, "0")}`,
        ),
    );

    fetchMock.mockImplementation(
      async (input: RequestInfo | URL) => {
        const url = new URL(
          String(input),
          "http://localhost",
        );

        const offset = Number(url.searchParams.get("offset"));

        if (offset === 0) {
          return jsonResponse({
            items: firstPageItems,
            total: 11,
            limit: 10,
            offset: 0,
          });
        }

        return jsonResponse({
          items: [makeItem(89)],
          total: 11,
          limit: 10,
          offset: 10,
        });
      },
    );

    render(<ReviewHistory />);

    expect(
      await screen.findByText(/PR #88/),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: /load more/i,
      }),
    );

    expect(
      await screen.findByText(/PR #89/),
    ).toBeInTheDocument();

    expect(fetchMock).toHaveBeenCalledTimes(2);

    const secondUrl = String(
      fetchMock.mock.calls[1][0],
    );

    expect(secondUrl).toContain("offset=10");
  });

  it("displays a message when an analysis has no completed report", async () => {
    const user = userEvent.setup();

    const failedItem = {
      ...makeItem(),
      status: "failed",
      total_findings: 0,
      completed_at: null,
    };

    fetchMock.mockImplementation(
      async (input: RequestInfo | URL) => {
        const url = String(input);

        if (url.includes("/detail?")) {
          return jsonResponse({
            item: failedItem,
            report: null,
          });
        }

        return jsonResponse({
          items: [failedItem],
          total: 1,
          limit: 10,
          offset: 0,
        });
      },
    );

    render(<ReviewHistory />);

    await screen.findByText("Security smoke test");

    await user.click(
      screen.getByRole("button", {
        name: /octocat\/CodeGuard/,
      }),
    );

    expect(
      await screen.findByText(
        /This analysis has no completed report available/,
      ),
    ).toBeInTheDocument();
  });
});
