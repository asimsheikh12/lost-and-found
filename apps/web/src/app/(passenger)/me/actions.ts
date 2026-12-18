"use server";

import { refresh } from "next/cache";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session";

/** Withdraws a report. One that closed in the meantime shows its new status after the refresh. */
export async function withdrawReportAction(reportId: string) {
  const { response } = await (await serverApi()).POST("/lost-reports/{report_id}/withdraw", {
    params: { path: { report_id: reportId } },
  });
  if (!response.ok && response.status !== 404) throw new Error(`Withdrawing failed with ${response.status}`);
  refresh();
}

/** "Keep looking". One extended or closed in the meantime shows as it is now after the refresh. */
export async function renewReportAction(reportId: string) {
  const { response } = await (await serverApi()).POST("/lost-reports/{report_id}/renew", {
    params: { path: { report_id: reportId } },
  });
  if (!response.ok && response.status !== 404) throw new Error(`Extending failed with ${response.status}`);
  refresh();
}

/** Deletes the passenger's account and signs them out. Refused while a claim of theirs is open. */
export async function deleteAccountAction() {
  const { response } = await (await serverApi()).DELETE("/auth/public/me");
  if (response.status === 409) redirect("/me?delete=claim_open");
  if (!response.ok && response.status !== 401) throw new Error(`Deleting the account failed with ${response.status}`);
  (await cookies()).delete(SESSION_COOKIE);
  redirect("/me?deleted=1");
}

/** Marks an alert as read and opens the page it's about. */
export async function openAlertAction(alertId: string, link: string) {
  const { response } = await (await serverApi()).POST("/notifications/{alert_id}/read", {
    params: { path: { alert_id: alertId } },
  });
  if (!response.ok && response.status !== 404) throw new Error(`Opening the alert failed with ${response.status}`);
  redirect(link);
}
