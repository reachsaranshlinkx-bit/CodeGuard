import "server-only";

import NextAuth from "next-auth";
import GitHub from "next-auth/providers/github";

import { isAllowedGitHubLogin } from "./lib/authz";
import { requireServerSecret } from "./lib/server-secrets";

function getGitHubLogin(profile: unknown): string | null {
  if (
    typeof profile !== "object" ||
    profile === null ||
    !("login" in profile)
  ) {
    return null;
  }

  const login = profile.login;

  return typeof login === "string"
    ? login.trim().toLowerCase()
    : null;
}

function getGitHubUserId(profile: unknown): string | null {
  if (
    typeof profile !== "object" ||
    profile === null ||
    !("id" in profile)
  ) {
    return null;
  }

  const id = profile.id;

  if (
    typeof id === "number" &&
    Number.isSafeInteger(id) &&
    id > 0
  ) {
    return String(id);
  }

  if (
    typeof id === "string" &&
    /^[1-9]\d*$/.test(id)
  ) {
    return id;
  }

  return null;
}

export const {
  handlers,
  auth,
  signIn,
  signOut,
} = NextAuth(() => {
  const githubClientId = process.env.AUTH_GITHUB_ID?.trim();

  if (!githubClientId) {
    throw new Error("AUTH_GITHUB_ID is not configured.");
  }

  const authSecret = requireServerSecret("AUTH_SECRET");

  const githubClientSecret = requireServerSecret(
    "AUTH_GITHUB_SECRET",
  );

  return {
    secret: authSecret,

    // Keep the HTTP E2E cookie name consistent with the test fixture.
    useSecureCookies:
      process.env.PLAYWRIGHT_TEST === "1" ? false : undefined,

    providers: [
      GitHub({
        clientId: githubClientId,
        clientSecret: githubClientSecret,
      }),
    ],

    pages: {
      signIn: "/login",
    },

    session: {
      strategy: "jwt",
      maxAge: 8 * 60 * 60,
    },

    callbacks: {
      async signIn({ profile }) {
        const githubLogin = getGitHubLogin(profile);
        const githubUserId = getGitHubUserId(profile);

        return (
          githubUserId !== null &&
          isAllowedGitHubLogin(githubLogin)
        );
      },

      async jwt({ token, profile }) {
        const githubLogin = getGitHubLogin(profile);
        const githubUserId = getGitHubUserId(profile);

        if (githubLogin) {
          token.githubLogin = githubLogin;
        }

        if (githubUserId) {
          token.githubUserId = githubUserId;
        }

        return token;
      },

      async session({ session, token }) {
        if (session.user) {
          if (typeof token.githubLogin === "string") {
            session.user.githubLogin = token.githubLogin;
          }

          if (typeof token.githubUserId === "string") {
            session.user.githubUserId = token.githubUserId;
          }
        }

        return session;
      },

      authorized({ auth, request }) {
        const pathname = request.nextUrl.pathname;

        if (pathname === "/login") {
          return true;
        }

        return isAllowedGitHubLogin(
          auth?.user?.githubLogin,
        );
      },
    },
  };
});
