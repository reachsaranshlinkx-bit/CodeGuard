
/**
 * Checks whether a GitHub username is approved to access CodeGuard.
 *
 * The allowlist is read at runtime and is never exposed to the browser.
 */
export function isAllowedGitHubLogin(login: unknown): boolean {
  if (typeof login !== "string") {
    return false;
  }

  const normalizedLogin = login.trim().toLowerCase();

  if (!normalizedLogin) {
    return false;
  }

  const allowedUsers = (
    process.env.CODEGUARD_ALLOWED_GITHUB_USERS ?? ""
  )
    .split(",")
    .map((username) => username.trim().toLowerCase())
    .filter(Boolean);

  return allowedUsers.includes(normalizedLogin);
}
