import { proxyCodeGuardGet } from "../../../../lib/codeguard-backend";

export const runtime = "nodejs";

export async function GET(request: Request) {
  const incomingUrl = new URL(request.url);
  const incomingParams = incomingUrl.searchParams;

  // Forward only supported history query parameters.
  const backendParams = new URLSearchParams();

  for (const key of ["limit", "offset", "status"]) {
    const value = incomingParams.get(key);

    if (value !== null) {
      backendParams.set(key, value);
    }
  }

  const query = backendParams.toString();

  const backendPath =
    `/api/v1/reviews/history${query ? `?${query}` : ""}`;

  return proxyCodeGuardGet(backendPath);
}
