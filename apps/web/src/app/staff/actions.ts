"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { refusal } from "@/lib/refusal";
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

/** An error to show, or a redirect to the staff home page. */
export async function changePasswordAction(_previous: string | null, formData: FormData): Promise<string | null> {
  // Sent exactly as typed, never trimmed.
  const current = String(formData.get("current"));
  const chosen = String(formData.get("chosen"));
  if (chosen !== formData.get("again")) return "The two new passwords don't match. Type them again.";
  const { error, response } = await (await serverApi()).POST("/auth/staff/password", {
    body: { current_password: current, new_password: chosen },
  });
  if (response.status === 401) redirect("/staff/sign-in");
  if (response.status === 422) return "Choose a password of 12 to 200 characters.";
  if (!response.ok) return refusal(error).message;
  // The old session ended with the old password.
  if (!(await keepSession(response, SESSION_HOURS * 60 * 60))) redirect("/staff/sign-in");
  redirect("/staff");
}

export type ForgotState = { sentTo?: string; error?: string; email?: string };

export async function forgotPasswordAction(_previous: ForgotState, formData: FormData): Promise<ForgotState> {
  const email = formText(formData.get("email"));
  const { error, response } = await (await serverApi()).POST("/auth/staff/forgot-password", { body: { email } });
  if (response.status === 422) return { error: "Check the email address.", email };
  return response.ok ? { sentTo: email } : { error: refusal(error).message, email };
}

export async function resetPasswordAction(token: string, _previous: string | null, formData: FormData): Promise<string | null> {
  const chosen = String(formData.get("chosen"));
  if (chosen !== formData.get("again")) return "The two new passwords don't match. Type them again.";
  const { error, response } = await (await serverApi()).POST("/auth/staff/reset-password", {
    body: { token, new_password: chosen },
  });
  if (response.status === 422) return "Choose a password of 12 to 200 characters.";
  if (!response.ok) return refusal(error).message;
  redirect("/staff/sign-in?reset=1");
}

export async function signOutAction() {
  await (await serverApi()).POST("/auth/logout");
  (await cookies()).delete(SESSION_COOKIE);
  redirect("/staff/sign-in");
}
