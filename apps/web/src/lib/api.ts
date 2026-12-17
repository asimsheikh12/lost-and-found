import { cookies, headers } from "next/headers";
import { createApiClient } from "@repo/api-client";

// Server-only address of FastAPI, the same one the /api rewrite uses (next.config.ts).
const API_INTERNAL_URL = process.env.API_INTERNAL_URL ?? "http://localhost:8000";

/** The API client for Server Components and Server Actions, carrying the visitor's cookies
 * and internet address, which the API's limits count by.
 * Pass sessionId to use a session started in this same action: Next doesn't promise that
 * cookies() shows a cookie set moments ago. */
export async function serverApi(sessionId?: string) {
  const store = await cookies();
  // The device id goes along too: a chat started before signing in belongs to it.
  const others = store.getAll().filter((c) => c.name !== "session");
  const cookie = sessionId
    ? [...others.map((c) => `${c.name}=${encodeURIComponent(c.value)}`), `session=${sessionId}`].join("; ")
    : store.toString();
  const address = (await headers()).get("x-forwarded-for");
  return createApiClient(API_INTERNAL_URL, {
    headers: { ...(cookie && { cookie }), ...(address && { "x-forwarded-for": address }) },
    // A stuck API must end in Next's error page, not a page that never loads.
    fetch: (request) => fetch(request, { signal: AbortSignal.timeout(10_000) }),
  });
}
