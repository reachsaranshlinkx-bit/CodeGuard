// @vitest-environment node

import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import { auth } from "../auth";
import { POST } from "../app/api/reviews/route";

vi.mock("../auth", () => ({
  auth: vi.fn(),
}));

const authMock = vi.mocked(auth);

function createRequest(body: string): Request {
  return new Request("http://localhost:3000/api/reviews", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body,
  });
}

function createValidPayload() {
  return {
    owner: "reachsaranshlinkx-bit",
    repo: "CodeGuard",
    pull_number: 72,
  };
}

describe("POST /api/reviews", () => {
  beforeEach(() => {
    // Reset the Auth.js mock for every test.
    authMock.mockReset();

    // Default test user: authenticated and approved.
    authMock.mockResolvedValue({
      user: {
        githubUserId: "987654321",
        githubLogin: "test-approved-user",
      },
    } as never);

    // Configure the approved-user allowlist for every test.
    vi.stubEnv(
      "CODEGUARD_ALLOWED_GITHUB_USERS",
      "test-approved-user",
    );

    // Configure the backend for every test.
    vi.stubEnv(
      "CODEGUARD_API_BASE_URL",
      "http://127.0.0.1:8000",
    );

    vi.stubEnv(
      "CODEGUARD_API_KEY",
      "test-only-api-key",
    );

    vi.stubEnv(
      "CODEGUARD_IDENTITY_SECRET",
      "test-identity-secret-value-at-least-32",
    );
  });

  afterEach(() => {
    authMock.mockReset();
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("returns 503 when server configuration is missing", async () => {
    vi.stubEnv("CODEGUARD_API_KEY", "");

    const response = await POST(
      createRequest(JSON.stringify(createValidPayload())),
    );

    expect(response.status).toBe(503);

    expect(await response.json()).toEqual({
      detail: "CodeGuard backend configuration is missing.",
    });
  });

  it("returns 400 for invalid JSON", async () => {
    const response = await POST(
      createRequest("{invalid-json"),
    );

    expect(response.status).toBe(400);

    expect(await response.json()).toEqual({
      detail: "Request body must contain valid JSON.",
    });
  });

  it("rejects invalid PR details without calling the backend", async () => {
    const fetchMock = vi.fn();

    vi.stubGlobal("fetch", fetchMock);

    const response = await POST(
      createRequest(
        JSON.stringify({
          owner: "",
          repo: "CodeGuard",
          pull_number: 72,
        }),
      ),
    );

    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards a valid request with the API key server-side", async () => {
    const upstreamPayload = {
      owner: "reachsaranshlinkx-bit",
      repo: "CodeGuard",
      pull_number: 72,
      title: "Test review",
    };

    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(upstreamPayload), {
        status: 200,
        headers: {
          "Content-Type": "application/json",
        },
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    const response = await POST(
      createRequest(JSON.stringify(createValidPayload())),
    );

    expect(response.status).toBe(200);

    const responseBody: unknown = await response.json();

    expect(responseBody).toEqual(upstreamPayload);
    expect(fetchMock).toHaveBeenCalledOnce();

    const [url, options] = fetchMock.mock.calls[0] as [
      string,
      RequestInit,
    ];

    expect(url).toBe(
      "http://127.0.0.1:8000/api/v1/reviews",
    );

    expect(options.method).toBe("POST");

    expect(options.headers).toMatchObject({
      "Content-Type": "application/json",
      "X-CodeGuard-API-Key": "test-only-api-key",
      "X-CodeGuard-Identity": expect.any(String),
    });

    expect(JSON.parse(String(options.body))).toEqual(
      createValidPayload(),
    );

    // Verify that the API key is not exposed in the response.
    expect(JSON.stringify(responseBody)).not.toContain(
      "test-only-api-key",
    );
  });

  it("preserves an upstream HTTP error status", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          detail: "GitHub access denied.",
        }),
        { status: 401 },
      ),
    );

    vi.stubGlobal("fetch", fetchMock);

    const response = await POST(
      createRequest(JSON.stringify(createValidPayload())),
    );

    expect(response.status).toBe(401);

    expect(await response.json()).toEqual({
      detail: "GitHub access denied.",
    });
  });

  it("returns 502 when the backend returns invalid JSON", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response("not-valid-json", { status: 200 }),
    );

    vi.stubGlobal("fetch", fetchMock);

    const response = await POST(
      createRequest(JSON.stringify(createValidPayload())),
    );

    expect(response.status).toBe(502);

    expect(await response.json()).toEqual({
      detail: "CodeGuard backend returned an invalid response.",
    });
  });

  it("returns 502 when the backend connection fails", async () => {
    const fetchMock = vi.fn().mockRejectedValue(
      new Error("Connection refused"),
    );

    vi.stubGlobal("fetch", fetchMock);

    const response = await POST(
      createRequest(JSON.stringify(createValidPayload())),
    );

    expect(response.status).toBe(502);

    expect(await response.json()).toEqual({
      detail: "Could not connect to the CodeGuard backend.",
    });
  });

  it("returns 504 when the backend request times out", async () => {
    const timeoutError = new Error("Request timed out");
    timeoutError.name = "TimeoutError";

    const fetchMock = vi.fn().mockRejectedValue(timeoutError);

    vi.stubGlobal("fetch", fetchMock);

    const response = await POST(
      createRequest(JSON.stringify(createValidPayload())),
    );

    expect(response.status).toBe(504);

    expect(await response.json()).toEqual({
      detail: "CodeGuard review request timed out.",
    });
  });

  it("returns 401 when the user is not authenticated", async () => {
    const fetchMock = vi.fn();

    vi.stubGlobal("fetch", fetchMock);

    authMock.mockResolvedValue(null as never);

    const response = await POST(
      createRequest(JSON.stringify(createValidPayload())),
    );

    expect(response.status).toBe(401);

    expect(await response.json()).toEqual({
      detail: "Authentication required.",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns 403 when the GitHub user is not approved", async () => {
    const fetchMock = vi.fn();

    vi.stubGlobal("fetch", fetchMock);

    authMock.mockResolvedValue({
      user: {
        githubLogin: "unapproved-user",
      },
    } as never);

    const response = await POST(
      createRequest(JSON.stringify(createValidPayload())),
    );

    expect(response.status).toBe(403);

    expect(await response.json()).toEqual({
      detail: "You are not authorized to access CodeGuard.",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });
});
