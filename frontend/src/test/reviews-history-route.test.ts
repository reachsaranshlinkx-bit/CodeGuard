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
import { GET as getHistory } from "../app/api/reviews/history/route";
import {
  GET as getHistoryDetail,
} from "../app/api/reviews/history/detail/route";

vi.mock("../auth", () => ({
  auth: vi.fn(),
}));

const authMock = vi.mocked(auth);

const ANALYSIS_ID = "0c951cfe-6f04-4f7e-807a-22d992e15c02";
const API_KEY = "test-only-api-key";

function createRequest(url: string): Request {
  return new Request(url, {
    method: "GET",
  });
}

function mockBackendResponse(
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

describe("Review history API routes", () => {
  beforeEach(() => {
    authMock.mockReset();

    authMock.mockResolvedValue({
      user: {
        githubUserId: "987654321",
        githubLogin: "test-approved-user",
      },
    } as never);

    vi.stubEnv(
      "CODEGUARD_ALLOWED_GITHUB_USERS",
      "test-approved-user",
    );

    vi.stubEnv(
      "CODEGUARD_API_BASE_URL",
      "http://127.0.0.1:8000",
    );

    vi.stubEnv("CODEGUARD_API_KEY", API_KEY);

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

  it("forwards a history list request with pagination", async () => {
    const payload = {
      items: [],
      total: 0,
      limit: 10,
      offset: 0,
    };

    const fetchMock = vi.fn().mockResolvedValue(
      mockBackendResponse(payload),
    );

    vi.stubGlobal("fetch", fetchMock);

    const response = await getHistory(
      createRequest(
        "http://localhost:3000/api/reviews/history?limit=10&offset=0",
      ),
    );

    expect(response.status).toBe(200);

    const responseBody: unknown = await response.json();

    expect(responseBody).toEqual(payload);
    expect(fetchMock).toHaveBeenCalledOnce();

    const [input, options] = fetchMock.mock.calls[0] as [
      URL | RequestInfo,
      RequestInit,
    ];

    expect(String(input)).toBe(
      "http://127.0.0.1:8000/api/v1/reviews/history?limit=10&offset=0",
    );

    expect(options.method).toBe("GET");
    expect(options.cache).toBe("no-store");

    expect(options.headers).toMatchObject({
      Accept: "application/json",
      "X-CodeGuard-API-Key": API_KEY,
      "X-CodeGuard-Identity": expect.any(String),
    });

    expect(JSON.stringify(responseBody)).not.toContain(API_KEY);
  });

  it("forwards only supported history query parameters", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      mockBackendResponse({
        items: [],
        total: 0,
        limit: 5,
        offset: 2,
      }),
    );

    vi.stubGlobal("fetch", fetchMock);

    const response = await getHistory(
      createRequest(
        "http://localhost:3000/api/reviews/history?limit=5&offset=2&status=failed&token=secret",
      ),
    );

    expect(response.status).toBe(200);

    const [input, options] = fetchMock.mock.calls[0] as [
      URL | RequestInfo,
      RequestInit,
    ];

    expect(options.headers).toMatchObject({
      Accept: "application/json",
      "X-CodeGuard-API-Key": API_KEY,
      "X-CodeGuard-Identity": expect.any(String),
    });

    expect(String(input)).toContain(
      "/api/v1/reviews/history?limit=5&offset=2&status=failed",
    );

    expect(String(input)).not.toContain("token");
  });

  it("returns 401 when the user is not authenticated", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    authMock.mockResolvedValue(null as never);

    const response = await getHistory(
      createRequest("http://localhost:3000/api/reviews/history"),
    );

    expect(response.status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns 403 when the user is not approved", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    authMock.mockResolvedValue({
      user: {
        githubLogin: "unapproved-user",
      },
    } as never);

    const response = await getHistory(
      createRequest("http://localhost:3000/api/reviews/history"),
    );

    expect(response.status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns 503 when backend configuration is missing", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    vi.stubEnv("CODEGUARD_API_KEY", "");

    const response = await getHistory(
      createRequest("http://localhost:3000/api/reviews/history"),
    );

    expect(response.status).toBe(503);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("preserves backend error status and response", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      mockBackendResponse(
        { detail: "Invalid API key." },
        401,
      ),
    );

    vi.stubGlobal("fetch", fetchMock);

    const response = await getHistory(
      createRequest("http://localhost:3000/api/reviews/history"),
    );

    expect(response.status).toBe(401);

    expect(await response.json()).toEqual({
      detail: "Invalid API key.",
    });
  });

  it("returns 502 when the backend returns invalid JSON", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response("invalid-json", { status: 200 }),
    );

    vi.stubGlobal("fetch", fetchMock);

    const response = await getHistory(
      createRequest("http://localhost:3000/api/reviews/history"),
    );

    expect(response.status).toBe(502);
  });

  it("returns 502 when the backend connection fails", async () => {
    const fetchMock = vi.fn().mockRejectedValue(
      new Error("Connection refused"),
    );

    vi.stubGlobal("fetch", fetchMock);

    const response = await getHistory(
      createRequest("http://localhost:3000/api/reviews/history"),
    );

    expect(response.status).toBe(502);
  });

  it("returns 504 when the backend request times out", async () => {
    const timeoutError = new Error("Request timed out");
    timeoutError.name = "TimeoutError";

    const fetchMock = vi.fn().mockRejectedValue(timeoutError);
    vi.stubGlobal("fetch", fetchMock);

    const response = await getHistory(
      createRequest("http://localhost:3000/api/reviews/history"),
    );

    expect(response.status).toBe(504);
  });

  it("forwards a valid history detail request", async () => {
    const payload = {
      item: {
        analysis_id: ANALYSIS_ID,
        owner: "octocat",
        repo: "CodeGuard",
        pull_number: 79,
        status: "succeeded",
      },
      report: null,
    };

    const fetchMock = vi.fn().mockResolvedValue(
      mockBackendResponse(payload),
    );

    vi.stubGlobal("fetch", fetchMock);

    const response = await getHistoryDetail(
      createRequest(
        `http://localhost:3000/api/reviews/history/detail?analysis_id=${ANALYSIS_ID}`,
      ),
    );

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual(payload);
    expect(fetchMock).toHaveBeenCalledOnce();

    const [input, options] = fetchMock.mock.calls[0] as [
      URL | RequestInfo,
      RequestInit,
    ];

    expect(options.headers).toMatchObject({
      Accept: "application/json",
      "X-CodeGuard-API-Key": API_KEY,
      "X-CodeGuard-Identity": expect.any(String),
    });

    expect(String(input)).toBe(
      `http://127.0.0.1:8000/api/v1/reviews/history/${ANALYSIS_ID}`,
    );
  });

  it("rejects a missing analysis ID", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const response = await getHistoryDetail(
      createRequest(
        "http://localhost:3000/api/reviews/history/detail",
      ),
    );

    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects an invalid analysis UUID", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const response = await getHistoryDetail(
      createRequest(
        "http://localhost:3000/api/reviews/history/detail?analysis_id=invalid-id",
      ),
    );

    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("preserves backend 404 for a missing analysis", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      mockBackendResponse(
        { detail: "Review history entry not found." },
        404,
      ),
    );

    vi.stubGlobal("fetch", fetchMock);

    const response = await getHistoryDetail(
      createRequest(
        `http://localhost:3000/api/reviews/history/detail?analysis_id=${ANALYSIS_ID}`,
      ),
    );

    expect(response.status).toBe(404);
  });
});
