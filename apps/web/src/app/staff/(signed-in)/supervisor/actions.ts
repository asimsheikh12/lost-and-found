"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { refusal } from "@/lib/passenger-session";
import { requireStaff } from "@/lib/staff-session";

function done(response: Response, error: unknown): void {
  if (!response.ok) redirect(`/staff/supervisor?error=${encodeURIComponent(refusal(error).message)}`);
  refresh();
}

export async function deactivateAction(staffId: string) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/supervisor/staff-accounts/{staff_id}/deactivate", {
    params: { path: { staff_id: staffId } },
  });
  done(response, error);
}

export async function clearFlagAction(accountId: string) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/supervisor/public-accounts/{account_id}/clear-flag", {
    params: { path: { account_id: accountId } },
  });
  done(response, error);
}
