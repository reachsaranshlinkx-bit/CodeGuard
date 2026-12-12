
import { expect, test } from "@playwright/test";

import {
  installTestSession,
} from "./fixtures/auth";

test("unauthenticated visitor is redirected to login", async ({
  page,
}) => {
  await page.goto("/");

  await expect(page).toHaveURL(/\/login(?:\?.*)?$/);

  await expect(
    page.getByRole("heading", {
      name: "Welcome to CodeGuard",
    }),
  ).toBeVisible();

  await expect(
    page.getByRole("button", {
      name: "Continue with GitHub",
    }),
  ).toBeVisible();
});

test("login page displays the GitHub sign-in option", async ({
  page,
}) => {
  await page.goto("/login");

  await expect(
    page.getByRole("heading", {
      name: "Welcome to CodeGuard",
    }),
  ).toBeVisible();

  await expect(
    page.getByRole("button", {
      name: "Continue with GitHub",
    }),
  ).toBeVisible();
});

test("authenticated but unauthorized GitHub user cannot access dashboard", async ({
  page,
  context,
  baseURL,
}) => {
  await installTestSession(
    context,
    baseURL,
    "not-approved-playwright-user",
  );

  await page.goto("/");

  await expect(page).toHaveURL(/\/login(?:\?.*)?$/);

  await expect(
    page.getByRole("heading", {
      name: "Welcome to CodeGuard",
    }),
  ).toBeVisible();
});
