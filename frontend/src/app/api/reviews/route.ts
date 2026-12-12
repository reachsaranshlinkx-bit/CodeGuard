import { auth } from "../../../auth";
import { isAllowedGitHubLogin } from "../../../lib/authz";
import { NextResponse } from "next/server";
import { readServerSecret } from "../../../lib/server-secrets";
import { createCodeGuardIdentityToken } from "../../../lib/codeguard-identity";

export const runtime = "nodejs";

function isRecord(value: unknown): value is Record<string, unknown> {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value)
  );
}

export async function POST(request: Request) {
  // Verify that the request has an authenticated session.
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
  // Only authorized requests may continue to the backend.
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

  let input: unknown;

  try {
    input = await request.json();
  } catch {
    return NextResponse.json(
      { detail: "Request body must contain valid JSON." },
      { status: 400 },
    );
  }

  if (!isRecord(input)) {
    return NextResponse.json(
      { detail: "Request body must be a JSON object." },
      { status: 400 },
    );
  }

  const owner =
    typeof input.owner === "string" ? input.owner.trim() : "";

  const repo =
    typeof input.repo === "string" ? input.repo.trim() : "";

  const pullNumber = input.pull_number;

  if (
    !owner ||
    owner.length > 100 ||
    !repo ||
    repo.length > 100 ||
    typeof pullNumber !== "number" ||
    !Number.isSafeInteger(pullNumber) ||
    pullNumber < 1
  ) {
    return NextResponse.json(
      {
        detail:
          "Provide a valid owner, repository and positive pull request number.",
      },
      { status: 400 },
    );
  }

  let endpoint: string;

  try {
    endpoint =
      `${baseUrl.replace(/\/+$/, "")}/api/v1/reviews`;

    const parsedUrl = new URL(endpoint);

    if (
      !["http:", "https:"].includes(parsedUrl.protocol) ||
      parsedUrl.username ||
      parsedUrl.password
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
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CodeGuard-API-Key": apiKey,
        "X-CodeGuard-Identity": identityToken,
      },
      body: JSON.stringify({
        owner,
        repo,
        pull_number: pullNumber,
      }),
      cache: "no-store",
      signal: AbortSignal.timeout(120_000),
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
      (error.name === "TimeoutError" || error.name === "AbortError")
    ) {
      return NextResponse.json(
        { detail: "CodeGuard review request timed out." },
        { status: 504 },
      );
    }

    return NextResponse.json(
      { detail: "Could not connect to the CodeGuard backend." },
      { status: 502 },
    );
  }
}
