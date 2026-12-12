import {
  afterEach,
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
import { signOut } from "next-auth/react";

import DashboardClient from "./dashboard-client";

vi.mock("next-auth/react", () => ({
  signOut: vi.fn().mockResolvedValue(undefined),
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const mockUser = {
  name: "Test User",
  githubLogin: "test-approved-user",
};

const mockReport = {
  owner: "reachsaranshlinkx-bit",
  repo: "CodeGuard",
  pull_number: 72,
  title: "feat: add standalone webhook worker process",
  html_url:
    "https://github.com/reachsaranshlinkx-bit/CodeGuard/pull/72",
  head_sha: "c509316abcdef1234567890",
  findings: [],
  files_analyzed: 4,
  files_with_unavailable_mapping: [],
  total_findings: 0,
  severity_counts: {
    critical: 0,
    high: 0,
    medium: 0,
    low: 0,
    info: 0,
  },
  ai_review_summary: null,
};

describe("CodeGuard dashboard", () => {
  it("signs out the authenticated user", async () => {
  const user = userEvent.setup();

  render(<DashboardClient user={mockUser} />);

  await user.click(
    screen.getByRole("button", {
      name: /sign out/i,
    }),
  );

  expect(signOut).toHaveBeenCalledWith({
    redirectTo: "/login",
  });
});
  it("renders the dashboard and PR form", () => {
    render(<DashboardClient user={mockUser} />);

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: /review code with confidence/i,
      }),
    ).toBeInTheDocument();

    expect(screen.getByLabelText(/github owner/i)).toBeInTheDocument();

    expect(screen.getByLabelText(/repository name/i)).toBeInTheDocument();

    expect(
      screen.getByLabelText(/pull request number/i),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: /analyze pull request/i,
      }),
    ).toBeInTheDocument();
  });

  it("submits a PR and displays the returned review report", async () => {
    const user = userEvent.setup();

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => mockReport,
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<DashboardClient user={mockUser} />);

    await user.type(
      screen.getByLabelText(/pull request number/i),
      "72",
    );

    await user.click(
      screen.getByRole("button", {
        name: /analyze pull request/i,
      }),
    );

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/reviews",
      expect.objectContaining({
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          owner: "reachsaranshlinkx-bit",
          repo: "CodeGuard",
          pull_number: 72,
        }),
      }),
    );

    expect(
      await screen.findByRole("heading", {
        name: mockReport.title,
      }),
    ).toBeInTheDocument();

    expect(screen.getByText("c509316")).toBeInTheDocument();
  });
  it("displays a backend error when the review request fails", async () => {
    const user = userEvent.setup();

    const fetchMock = vi.fn(
      async (input: RequestInfo | URL) => {
        const url = String(input);

        // The history request should succeed with an empty result.
        if (url.startsWith("/api/reviews/history")) {
          return new Response(
            JSON.stringify({
              items: [],
              total: 0,
              limit: 10,
              offset: 0,
            }),
            {
              status: 200,
              headers: {
                "Content-Type": "application/json",
              },
            },
          );
        }

        // The PR review request should return the expected error.
        return new Response(
          JSON.stringify({
            detail: "GitHub access denied.",
          }),
          {
            status: 401,
            headers: {
              "Content-Type": "application/json",
            },
          },
        );
      },
    );

    vi.stubGlobal("fetch", fetchMock);

    render(<DashboardClient user={mockUser} />);

    await user.type(
      screen.getByLabelText(/pull request number/i),
      "72",
    );

    await user.click(
      screen.getByRole("button", {
        name: /analyze pull request/i,
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "GitHub access denied.",
    );

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/reviews",
      expect.objectContaining({
        method: "POST",
      }),
    );
  });
});
