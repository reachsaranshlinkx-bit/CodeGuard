
import {
  mkdtempSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import {
  readServerSecret,
  requireServerSecret,
  type ServerSecretName,
} from "./server-secrets";

const SECRET_NAMES: ServerSecretName[] = [
  "AUTH_SECRET",
  "AUTH_GITHUB_SECRET",
  "CODEGUARD_API_KEY",
  "CODEGUARD_IDENTITY_SECRET",
];

let secretsDir: string;
let originalValues: Record<
  ServerSecretName,
  string | undefined
>;

beforeEach(() => {
  originalValues = {
    AUTH_SECRET: process.env.AUTH_SECRET,
    AUTH_GITHUB_SECRET: process.env.AUTH_GITHUB_SECRET,
    CODEGUARD_API_KEY: process.env.CODEGUARD_API_KEY,
    CODEGUARD_IDENTITY_SECRET:
      process.env.CODEGUARD_IDENTITY_SECRET,
  };

  for (const name of SECRET_NAMES) {
    delete process.env[name];
  }

  secretsDir = mkdtempSync(
    join(tmpdir(), "codeguard-secrets-"),
  );
});

afterEach(() => {
  vi.unstubAllEnvs();

  for (const name of SECRET_NAMES) {
    const original = originalValues[name];

    if (original === undefined) {
      delete process.env[name];
    } else {
      process.env[name] = original;
    }
  }

  rmSync(secretsDir, {
    recursive: true,
    force: true,
  });
});

describe("readServerSecret", () => {
  it("reads a secret from a mounted file", () => {
    writeFileSync(
      join(secretsDir, "AUTH_SECRET"),
      "test-file-secret\n",
      "utf8",
    );

    expect(
      readServerSecret("AUTH_SECRET", secretsDir),
    ).toBe("test-file-secret");
  });

  it("prefers an environment variable over a secret file", () => {
    writeFileSync(
      join(secretsDir, "AUTH_SECRET"),
      "file-secret",
      "utf8",
    );

    vi.stubEnv("AUTH_SECRET", "environment-secret");

    expect(
      readServerSecret("AUTH_SECRET", secretsDir),
    ).toBe("environment-secret");
  });

  it("does not fall back to a file when the environment value is empty", () => {
    writeFileSync(
      join(secretsDir, "AUTH_SECRET"),
      "file-secret",
      "utf8",
    );

    vi.stubEnv("AUTH_SECRET", "");

    expect(
      readServerSecret("AUTH_SECRET", secretsDir),
    ).toBeUndefined();
  });

  it("returns undefined when the secret is missing", () => {
    expect(
      readServerSecret("AUTH_SECRET", secretsDir),
    ).toBeUndefined();
  });

  it("rejects internal line breaks", () => {
    writeFileSync(
      join(secretsDir, "AUTH_SECRET"),
      "first-line\nsecond-line",
      "utf8",
    );

    expect(() =>
      readServerSecret("AUTH_SECRET", secretsDir),
    ).toThrow("contains invalid line breaks");
  });

  it("rejects a missing required secret", () => {
    expect(() =>
      requireServerSecret("AUTH_SECRET", secretsDir),
    ).toThrow("is not configured");
  });
});
