import { cookies } from "next/headers";
import { createApiClient } from "@repo/api-client";

// Server-only address of FastAPI, the same one the /api rewrite uses (next.config.ts).
const API_INTERNAL_URL = process.env.API_INTERNAL_URL ?? "http://localhost:8000";

/** The API client for Server Components and Server Actions, carrying the visitor's cookies. */
export async function serverApi() {
  const cookie = (await cookies()).toString();
  return createApiClient(API_INTERNAL_URL, {
    headers: cookie ? { cookie } : undefined,
    // A stuck API must end in Next's error page, not a page that never loads.
    fetch: (request) => fetch(request, { signal: AbortSignal.timeout(10_000) }),
  });
}
