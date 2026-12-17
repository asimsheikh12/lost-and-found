"use server";

import { refresh } from "next/cache";
import { serverApi } from "@/lib/api";

/** Withdraws a report. One that closed in the meantime shows its new status after the refresh. */
export async function withdrawReportAction(reportId: string) {
  const { response } = await (await serverApi()).POST("/lost-reports/{report_id}/withdraw", {
    params: { path: { report_id: reportId } },
  });
  if (!response.ok && response.status !== 404) throw new Error(`Withdrawing failed with ${response.status}`);
  refresh();
}
