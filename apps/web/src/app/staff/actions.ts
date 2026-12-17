"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { keepSession, SESSION_COOKIE } from "@/lib/session";
import { SESSION_HOURS } from "@/lib/staff-session";

export async function signInAction(formData: FormData) {
  const username = formText(formData.get("username"));
  const password = formData.get("password");
  // Passwords are sent exactly as typed, never trimmed.
  if (typeof password !== "string") redirect("/staff/sign-in?error=1");

  const { data, response } = await (await serverApi()).POST("/auth/staff/login", { body: { username, password } });
  if (response.status === 429) redirect("/staff/sign-in?error=tries");
  if (!data || !(await keepSession(response, SESSION_HOURS * 60 * 60))) redirect("/staff/sign-in?error=1");
  redirect("/staff");
}

export async function signOutAction() {
  await (await serverApi()).POST("/auth/logout");
  (await cookies()).delete(SESSION_COOKIE);
  redirect("/staff/sign-in");
}
