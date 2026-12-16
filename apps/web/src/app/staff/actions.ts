"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { signIn, signOut } from "@/lib/fake-data";
import { formText } from "@/lib/form";
import { SESSION_COOKIE, SESSION_HOURS } from "@/lib/staff-session";

export async function signInAction(formData: FormData) {
  const username = formText(formData.get("username"));
  const password = formData.get("password");
  // Passwords are compared exactly, never trimmed.
  const sessionId = typeof password === "string" ? signIn(username, password) : null;
  if (!sessionId) redirect("/staff/sign-in?error=1");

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
  const store = await cookies();
  const sessionId = store.get(SESSION_COOKIE)?.value;
  if (sessionId) signOut(sessionId);
  store.delete(SESSION_COOKIE);
  redirect("/staff/sign-in");
}
