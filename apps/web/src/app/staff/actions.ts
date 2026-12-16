"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { SESSION_COOKIE, SESSION_HOURS } from "@/lib/staff-session";

export async function signInAction(formData: FormData) {
  const username = formText(formData.get("username"));
  const password = formData.get("password");
  // Passwords are sent exactly as typed, never trimmed.
  if (typeof password !== "string") redirect("/staff/sign-in?error=1");

  const { data, response } = await (await serverApi()).POST("/auth/staff/login", { body: { username, password } });
  // The API's Set-Cookie reaches this server, not the browser, so pass the session id on.
  const sessionId = response.headers
    .getSetCookie()
    .map((c) => c.match(new RegExp(`^${SESSION_COOKIE}=([^;]+)`))?.[1])
    .find(Boolean);
  if (!data || !sessionId) redirect("/staff/sign-in?error=1");

  (await cookies()).set(SESSION_COOKIE, sessionId, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    maxAge: SESSION_HOURS * 60 * 60,
    path: "/",
  });
  redirect("/staff");
}

export async function signOutAction() {
  await (await serverApi()).POST("/auth/logout");
  (await cookies()).delete(SESSION_COOKIE);
  redirect("/staff/sign-in");
}
