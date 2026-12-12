import { decode, encode } from "next-auth/jwt";
import {
  expect,
  test as base,
  type BrowserContext,
} from "@playwright/test";

export const E2E_GITHUB_LOGIN = "codeguard-playwright-e2e";
export const E2E_GITHUB_USER_ID = "987654321";

export async function installTestSession(
  context: BrowserContext,
  baseURL: string | undefined,
  githubLogin = E2E_GITHUB_LOGIN,
): Promise<void> {
  // 1. Validate the application URL.
  if (!baseURL) {
    throw new Error("Playwright baseURL is missing.");
  }

  const applicationUrl = new URL(baseURL);

  // 2. Use the same secret as the Next.js server.
  const secret = process.env.AUTH_SECRET;

  if (!secret || secret.length < 32) {
    throw new Error(
      "AUTH_SECRET is missing or does not meet the minimum test requirement.",
    );
  }

  const normalizedLogin = githubLogin.trim().toLowerCase();

  if (!normalizedLogin) {
    throw new Error("Test GitHub login cannot be empty.");
  }

  // 3. Match Auth.js cookie configuration.
  const secure = applicationUrl.protocol === "https:";

  const cookieName = secure
    ? "__Secure-authjs.session-token"
    : "authjs.session-token";

  // 4. Generate an Auth.js-compatible encrypted session.
  const token = await encode({
    token: {
      sub: "codeguard-playwright-user",
      name: "CodeGuard Playwright User",
      email: "playwright@example.invalid",
      githubLogin: normalizedLogin,
      githubUserId: E2E_GITHUB_USER_ID,
    },
    secret,
    salt: cookieName,
    maxAge: 8 * 60 * 60,
  });

  // 5. Verify local encoding and decoding.
  const decoded = await decode({
    token,
    secret,
    salt: cookieName,
  });

  if (
    decoded?.sub !== "codeguard-playwright-user" ||
    decoded?.githubLogin !== normalizedLogin ||
    decoded?.githubUserId !== E2E_GITHUB_USER_ID
  ) {
    throw new Error(
      "E2E session failed its local encryption/decryption check.",
    );
  }

  // 6. Install the session cookie in the browser.
  await context.addCookies([
    {
      name: cookieName,
      value: token,
      url: applicationUrl.origin,
      httpOnly: true,
      secure,
      sameSite: "Lax",
    },
  ]);

  // 7. Verify that the running Next.js server can decrypt the session.
  const sessionResponse = await context.request.get(
    new URL("/api/auth/session", applicationUrl).toString(),
  );

  if (!sessionResponse.ok()) {
    throw new Error(
      `Auth.js session endpoint returned HTTP ${sessionResponse.status()}.`,
    );
  }

  const session = (await sessionResponse.json()) as {
    user?: {
      githubLogin?: string;
      githubUserId?: string;
    };
  } | null;

  if (
    session?.user?.githubLogin?.toLowerCase() !== normalizedLogin ||
    session?.user?.githubUserId !== E2E_GITHUB_USER_ID
  ) {
    throw new Error(
      "Next.js did not recognize the expected authenticated E2E session. Check AUTH_SECRET and session cookie configuration.",
    );
  }
} // Important: closes installTestSession()

// Authenticated fixture for approved-user dashboard tests.
export const test = base.extend({
  page: async ({ page, context, baseURL }, runTest) => {
    await installTestSession(context, baseURL);
    await runTest(page);
  },
});

export { expect };
