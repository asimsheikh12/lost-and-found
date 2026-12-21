"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import type { Schemas } from "@repo/api-client";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { refusal } from "@/lib/passenger-session";
import { requireStaff } from "@/lib/staff-session";

// The API refuses anyone but a supervisor, so these only check that someone is signed in.

// `made` is shown once and never stored. What was typed comes back in `username` and `counter`.
export type StaffState = { made?: Schemas["StaffPassword"]; error?: string; username?: string; counter?: string };

export async function createStaffAction(_previous: StaffState, formData: FormData): Promise<StaffState> {
  await requireStaff();
  const username = formText(formData.get("username"));
  const counter = formText(formData.get("counter"));
  const { data, error, response } = await (await serverApi()).POST("/supervisor/staff-accounts", {
    body: { username, service_counter_id: counter },
  });
  if (!data) {
    const message =
      response.status === 422
        ? "Choose a counter, and a username of 3 to 40 letters, numbers, dots, dashes or underscores."
        : refusal(error).message;
    return { error: message, username, counter };
  }
  refresh();
  return { made: data, counter };
}

export async function newPasswordAction(staffId: string): Promise<StaffState> {
  await requireStaff();
  const { data, error } = await (await serverApi()).POST("/supervisor/staff-accounts/{staff_id}/new-password", {
    params: { path: { staff_id: staffId } },
  });
  return data ? { made: data } : { error: refusal(error).message };
}

export async function deactivateAction(staffId: string) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/supervisor/staff-accounts/{staff_id}/deactivate", {
    params: { path: { staff_id: staffId } },
  });
  if (!response.ok) redirect(`/staff?error=${encodeURIComponent(refusal(error).message)}`);
  refresh();
}
