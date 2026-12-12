import { NextResponse } from "next/server";

import { proxyCodeGuardGet } from "../../../../../lib/codeguard-backend";

export const runtime = "nodejs";

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export async function GET(request: Request) {
  const incomingUrl = new URL(request.url);

  const analysisId = incomingUrl.searchParams.get("analysis_id");

  if (!analysisId || !UUID_PATTERN.test(analysisId)) {
    return NextResponse.json(
      { detail: "A valid analysis_id UUID is required." },
      { status: 400 },
    );
  }

  const backendPath =
    `/api/v1/reviews/history/${encodeURIComponent(analysisId)}`;

  return proxyCodeGuardGet(backendPath);
}
