
import { afterEach, describe, expect, it, vi } from "vitest";

import { isAllowedGitHubLogin } from "./authz";

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("isAllowedGitHubLogin", () => {
  it("allows an approved GitHub username", () => {
    vi.stubEnv(
      "CODEGUARD_ALLOWED_GITHUB_USERS",
      "reachsaranshlinkx-bit",
    );

    expect(
      isAllowedGitHubLogin("reachsaranshlinkx-bit"),
    ).toBe(true);
  });

  it("rejects an unapproved GitHub username", () => {
    vi.stubEnv(
      "CODEGUARD_ALLOWED_GITHUB_USERS",
      "approved-user",
    );

    expect(
      isAllowedGitHubLogin("unapproved-user"),
    ).toBe(false);
  });

  it("compares usernames without case sensitivity", () => {
    vi.stubEnv(
      "CODEGUARD_ALLOWED_GITHUB_USERS",
      "Approved-User",
    );

    expect(
      isAllowedGitHubLogin("approved-user"),
    ).toBe(true);
  });

  it("trims whitespace from usernames", () => {
    vi.stubEnv(
      "CODEGUARD_ALLOWED_GITHUB_USERS",
      " approved-user ",
    );

    expect(
      isAllowedGitHubLogin(" approved-user "),
    ).toBe(true);
  });

  it("supports multiple approved usernames", () => {
    vi.stubEnv(
      "CODEGUARD_ALLOWED_GITHUB_USERS",
      "user-one,user-two,user-three",
    );

    expect(isAllowedGitHubLogin("user-two")).toBe(true);
  });

  it("rejects all users when the allowlist is empty", () => {
    vi.stubEnv("CODEGUARD_ALLOWED_GITHUB_USERS", "");

    expect(isAllowedGitHubLogin("approved-user")).toBe(false);
  });

  it("rejects missing usernames", () => {
    vi.stubEnv(
      "CODEGUARD_ALLOWED_GITHUB_USERS",
      "approved-user",
    );

    expect(isAllowedGitHubLogin(null)).toBe(false);
    expect(isAllowedGitHubLogin(undefined)).toBe(false);
  });

  it("rejects non-string usernames", () => {
    vi.stubEnv(
      "CODEGUARD_ALLOWED_GITHUB_USERS",
      "approved-user",
    );

    expect(isAllowedGitHubLogin(123)).toBe(false);
    expect(isAllowedGitHubLogin({ login: "approved-user" })).toBe(false);
  });
});
