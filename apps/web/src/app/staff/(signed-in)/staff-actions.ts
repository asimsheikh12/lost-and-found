"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { refusal } from "@/lib/passenger-session";
import { requireStaff } from "@/lib/staff-session";

// The API refuses anyone but a supervisor, so these only check that someone is signed in.

// `sentTo` got the sign-in details. What was typed comes back in `email` and `counter`.
export type StaffState = { sentTo?: string; error?: string; email?: string; counter?: string };

export async function createStaffAction(_previous: StaffState, formData: FormData): Promise<StaffState> {
  await requireStaff();
  const email = formText(formData.get("email"));
  const counter = formText(formData.get("counter"));
  const { error, response } = await (await serverApi()).POST("/supervisor/staff-accounts", {
    body: { email, service_counter_id: counter },
  });
  if (!response.ok) {
    const message =
      response.status === 422 ? "Check the email address, and choose a counter." : refusal(error).message;
    return { error: message, email, counter };
  }
  refresh();
  return { sentTo: email, counter };
}

export async function newPasswordAction(staffId: string, email: string): Promise<StaffState> {
  await requireStaff();
  const { error, response } = await (await serverApi()).POST("/supervisor/staff-accounts/{staff_id}/new-password", {
    params: { path: { staff_id: staffId } },
  });
  return response.ok ? { sentTo: email } : { error: refusal(error).message };
}

export async function deactivateAction(staffId: string) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/supervisor/staff-accounts/{staff_id}/deactivate", {
    params: { path: { staff_id: staffId } },
  });
  if (!response.ok) redirect(`/staff?error=${encodeURIComponent(refusal(error).message)}`);
  refresh();
}
