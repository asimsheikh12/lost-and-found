"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";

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

/** Marks an alert as read and opens the page it's about. */
export async function openAlertAction(alertId: string, link: string) {
  const { response } = await (await serverApi()).POST("/notifications/{alert_id}/read", {
    params: { path: { alert_id: alertId } },
  });
  if (!response.ok && response.status !== 404) throw new Error(`Opening the alert failed with ${response.status}`);
  redirect(link);
}
