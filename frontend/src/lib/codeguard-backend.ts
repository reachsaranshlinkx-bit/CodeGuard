import "server-only";

import { NextResponse } from "next/server";

import { auth } from "../auth";
import { isAllowedGitHubLogin } from "./authz";
import { readServerSecret } from "./server-secrets";
import { createCodeGuardIdentityToken } from "./codeguard-identity";
/**
 * Authenticates the current GitHub user and proxies a GET request
 * to the CodeGuard backend.
 *
 * The backend API key is never exposed to the browser.
 */
export async function proxyCodeGuardGet(
  backendPath: string,
): Promise<NextResponse> {
  const session = await auth();

  if (!session?.user) {
    return NextResponse.json(
      { detail: "Authentication required." },
      { status: 401 },
    );
  }

  if (!isAllowedGitHubLogin(session.user.githubLogin)) {
    return NextResponse.json(
      { detail: "You are not authorized to access CodeGuard." },
      { status: 403 },
    );
  }
  const githubUserId = session.user.githubUserId;
  const githubLogin = session.user.githubLogin;

  if (
    typeof githubUserId !== "string" ||
    !githubUserId.trim()
  ) {
    return NextResponse.json(
      { detail: "GitHub identity is missing. Please sign in again." },
      { status: 401 },
    );
  }

  let identityToken: string;

  try {
    identityToken = await createCodeGuardIdentityToken({
      githubUserId,
      githubLogin,
    });
  } catch {
    return NextResponse.json(
      { detail: "CodeGuard identity signing is not configured." },
      { status: 500 },
    );
  }

  const baseUrl = process.env.CODEGUARD_API_BASE_URL?.trim();

  let apiKey: string | undefined;

  try {
    apiKey = readServerSecret("CODEGUARD_API_KEY");
  } catch {
    return NextResponse.json(
      { detail: "CodeGuard backend configuration is invalid." },
      { status: 500 },
    );
  }

  if (!baseUrl || !apiKey?.trim()) {
    return NextResponse.json(
      { detail: "CodeGuard backend configuration is missing." },
      { status: 503 },
    );
  }

  let endpoint: URL;

  try {
    endpoint = new URL(
      `${baseUrl.replace(/\/+$/, "")}${backendPath}`,
    );

    if (
      !["http:", "https:"].includes(endpoint.protocol) ||
      endpoint.username ||
      endpoint.password
    ) {
      throw new Error("Unsupported backend URL.");
    }
  } catch {
    return NextResponse.json(
      { detail: "CodeGuard backend URL is invalid." },
      { status: 500 },
    );
  }

  try {
    const upstream = await fetch(endpoint, {
      method: "GET",
      headers: {
        Accept: "application/json",
        "X-CodeGuard-API-Key": apiKey,
        "X-CodeGuard-Identity": identityToken,
      },
      cache: "no-store",
      signal: AbortSignal.timeout(30_000),
    });

    const responseText = await upstream.text();

    let responseData: unknown;

    try {
      responseData = responseText
        ? JSON.parse(responseText)
        : {};
    } catch {
      return NextResponse.json(
        { detail: "CodeGuard backend returned an invalid response." },
        { status: 502 },
      );
    }

    return NextResponse.json(responseData, {
      status: upstream.status,
    });
  } catch (error) {
    if (
      error instanceof Error &&
      (error.name === "TimeoutError" ||
        error.name === "AbortError")
    ) {
      return NextResponse.json(
        { detail: "CodeGuard history request timed out." },
        { status: 504 },
      );
    }

    return NextResponse.json(
      { detail: "Could not connect to the CodeGuard backend." },
      { status: 502 },
    );
  }
}