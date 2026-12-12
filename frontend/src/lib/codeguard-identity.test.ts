// @vitest-environment node
import { jwtVerify } from "jose";
import {
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import { createCodeGuardIdentityToken } from "./codeguard-identity";
import { requireServerSecret } from "./server-secrets";

vi.mock("./server-secrets", () => ({
  requireServerSecret: vi.fn(),
}));

const TEST_SECRET =
  "test-identity-secret-value-at-least-32";

const TEST_USER = {
  githubUserId: "987654321",
  githubLogin: "Test-User",
};

describe("createCodeGuardIdentityToken", () => {
  beforeEach(() => {
    vi.mocked(requireServerSecret).mockReset();
    vi.mocked(requireServerSecret).mockReturnValue(TEST_SECRET);
  });

  it("creates a correctly signed identity token", async () => {
    const token = await createCodeGuardIdentityToken(TEST_USER);

    const key = new TextEncoder().encode(TEST_SECRET);

    const { payload, protectedHeader } = await jwtVerify(
      token,
      key,
      {
        algorithms: ["HS256"],
        issuer: "codeguard-frontend",
        audience: "codeguard-api",
      },
    );

    expect(protectedHeader).toMatchObject({
      alg: "HS256",
      typ: "JWT",
    });

    expect(payload.sub).toBe("987654321");
    expect(payload.github_login).toBe("test-user");

    expect(payload.iat).toEqual(expect.any(Number));
    expect(payload.exp).toEqual(expect.any(Number));

    expect(payload.exp! - payload.iat!).toBe(120);

    expect(requireServerSecret).toHaveBeenCalledWith(
      "CODEGUARD_IDENTITY_SECRET",
    );
  });

  it("rejects a missing GitHub user ID", async () => {
    await expect(
      createCodeGuardIdentityToken({
        githubUserId: null,
        githubLogin: "test-user",
      }),
    ).rejects.toThrow("incomplete or invalid");

    expect(requireServerSecret).not.toHaveBeenCalled();
  });

  it("rejects an invalid GitHub user ID", async () => {
    await expect(
      createCodeGuardIdentityToken({
        githubUserId: "invalid-id",
        githubLogin: "test-user",
      }),
    ).rejects.toThrow("incomplete or invalid");
  });

  it("rejects a missing GitHub login", async () => {
    await expect(
      createCodeGuardIdentityToken({
        githubUserId: "987654321",
        githubLogin: null,
      }),
    ).rejects.toThrow("incomplete or invalid");
  });

  it("fails when the identity secret is unavailable", async () => {
    vi.mocked(requireServerSecret).mockImplementation(() => {
      throw new Error(
        "Required server secret CODEGUARD_IDENTITY_SECRET is not configured.",
      );
    });

    await expect(
      createCodeGuardIdentityToken(TEST_USER),
    ).rejects.toThrow("CODEGUARD_IDENTITY_SECRET");
  });
});