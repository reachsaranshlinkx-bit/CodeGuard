
import { redirect } from "next/navigation";

import { auth, signIn } from "../../auth";
import { isAllowedGitHubLogin } from "../../lib/authz";

async function signInWithGitHub() {
  "use server";

  await signIn("github", {
    redirectTo: "/",
  });
}

export default async function LoginPage() {
  const session = await auth();

  if (
    session?.user &&
    isAllowedGitHubLogin(session.user.githubLogin)
  ) {
    redirect("/");
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 p-6 text-white">
      <section className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900 p-8 text-center">
        <div className="mb-6 text-3xl font-bold">
          CodeGuard
        </div>

        <h1 className="mb-3 text-2xl font-semibold">
          Welcome to CodeGuard
        </h1>

        <p className="mb-8 text-sm text-slate-400">
          Sign in with an approved GitHub account
          to access your developer workspace.
        </p>

        <form action={signInWithGitHub}>
          <button
            type="submit"
            className="w-full rounded-lg bg-white px-5 py-3 font-semibold text-slate-900 hover:bg-slate-200"
          >
            Continue with GitHub
          </button>
        </form>

        <p className="mt-6 text-xs text-slate-500">
          Private CodeGuard workspace
        </p>
      </section>
    </main>
  );
}
