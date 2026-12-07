
import { expect, test } from "@playwright/test";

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

test("dashboard loads without browser or hydration errors", async ({
  page,
}) => {
  const browserErrors: string[] = [];

  page.on("console", (message) => {
    if (message.type() === "error") {
      browserErrors.push(message.text());
    }
  });

  page.on("pageerror", (error) => {
    browserErrors.push(error.message);
  });

  await page.goto("/");

  await expect(
    page.getByRole("heading", {
      level: 1,
      name: /review code with confidence/i,
    }),
  ).toBeVisible();

  await expect(
    page.getByText("Backend API connected"),
  ).toBeVisible();

  expect(browserErrors).toEqual([]);
});

test("user submits a PR and sees the review report", async ({
  page,
}) => {
  await page.route("**/api/reviews", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(mockReport),
    });
  });

  await page.goto("/");

  await page.getByLabel("GitHub owner").fill(
    "reachsaranshlinkx-bit",
  );

  await page.getByLabel("Repository name").fill("CodeGuard");

  await page.getByLabel("Pull request number").fill("72");

  const requestPromise = page.waitForRequest(
    (request) =>
      request.url().endsWith("/api/reviews") &&
      request.method() === "POST",
  );

  await page.getByRole("button", {
    name: /analyze pull request/i,
  }).click();

  const request = await requestPromise;

  expect(request.postDataJSON()).toEqual({
    owner: "reachsaranshlinkx-bit",
    repo: "CodeGuard",
    pull_number: 72,
  });

  await expect(
    page.getByRole("heading", {
      name: mockReport.title,
    }),
  ).toBeVisible();

  await expect(
    page.getByText("No findings returned by the current rules."),
  ).toBeVisible();
});

test("user sees an API error when the review request fails", async ({
  page,
}) => {
  await page.route("**/api/reviews", async (route) => {
    await route.fulfill({
      status: 502,
      contentType: "application/json",
      body: JSON.stringify({
        detail: "GitHub access denied.",
      }),
    });
  });

  await page.goto("/");

  await page.getByLabel("Pull request number").fill("72");

  await page.getByRole("button", {
    name: /analyze pull request/i,
  }).click();

  await expect(
    page
      .getByRole("alert")
      .filter({ hasText: "GitHub access denied." }),
  ).toBeVisible();
});
