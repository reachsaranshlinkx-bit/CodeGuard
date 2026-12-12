
import { redirect } from "next/navigation";

import { auth } from "../auth";
import { isAllowedGitHubLogin } from "../lib/authz";
import DashboardClient from "./dashboard-client";

export default async function Home() {
  const session = await auth();

  const githubLogin = session?.user?.githubLogin;

  if (
    typeof githubLogin !== "string" ||
    !isAllowedGitHubLogin(githubLogin)
  ) {
    redirect("/login");
  }

  const name =
    session?.user?.name?.trim() || githubLogin;

  return (
    <DashboardClient
      user={{
        name,
        githubLogin,
      }}
    />
  );
}
