import "server-only";

import { readFileSync } from "node:fs";
import { join } from "node:path";

export type ServerSecretName =
  | "AUTH_SECRET"
  | "AUTH_GITHUB_SECRET"
  | "CODEGUARD_API_KEY"
  | "CODEGUARD_IDENTITY_SECRET";

const DEFAULT_SECRETS_DIR = "/run/secrets";

function isNodeError(error: unknown): error is NodeJS.ErrnoException {
  return error instanceof Error && "code" in error;
}

function normalizeSecret(
  value: string,
  name: ServerSecretName,
): string | undefined {
  const normalized = value.trim();

  if (!normalized) {
    return undefined;
  }

  if (/[\r\n]/.test(normalized)) {
    throw new Error(
      `Server secret ${name} contains invalid line breaks.`,
    );
  }

  return normalized;
}

/**
 * Reads a server-side secret from the process environment first,
 * then falls back to a mounted secret file.
 *
 * Environment variables deliberately have higher priority.
 */
export function readServerSecret(
  name: ServerSecretName,
  secretsDir = DEFAULT_SECRETS_DIR,
): string | undefined {
  const environmentValue = process.env[name];

  if (environmentValue !== undefined) {
    return normalizeSecret(environmentValue, name);
  }

  let fileValue: string;

  try {
    const secretPath = join(
      /* turbopackIgnore: true */ secretsDir,
      name,
    );

    fileValue = readFileSync(secretPath, "utf8");
  } catch (error) {
    if (isNodeError(error) && error.code === "ENOENT") {
      return undefined;
    }

    // Never include secret contents in an error.
    throw new Error(
      `Unable to read server secret file ${name}.`,
    );
  }

  return normalizeSecret(fileValue, name);
}

export function requireServerSecret(
  name: ServerSecretName,
  secretsDir = DEFAULT_SECRETS_DIR,
): string {
  const value = readServerSecret(name, secretsDir);

  if (!value) {
    throw new Error(
      `Required server secret ${name} is not configured.`,
    );
  }

  return value;
}
