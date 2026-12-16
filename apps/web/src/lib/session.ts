import { cookies } from "next/headers";

// Must match SESSION_COOKIE in the API (app/auth.py). Staff and passengers share it.
export const SESSION_COOKIE = "session";

/** The API's Set-Cookie reaches this server, not the browser, so pass the session id on.
 * Returns the session id, or null if the response had none. */
export async function keepSession(response: Response, maxAgeSeconds: number): Promise<string | null> {
  const sessionId = response.headers
    .getSetCookie()
    .map((c) => c.match(new RegExp(`^${SESSION_COOKIE}=([^;]+)`))?.[1])
    .find(Boolean);
  if (!sessionId) return null;
  (await cookies()).set(SESSION_COOKIE, sessionId, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    maxAge: maxAgeSeconds,
    path: "/",
  });
  return sessionId;
}
