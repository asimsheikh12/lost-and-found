"use server";

import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { requireStaff } from "@/lib/staff-session";

/** A claim code a claimant shows at the counter, to their claim. A report code (R-...) opens
 * the report, and a reference code from a shelf tag (LF-...) the item page. */
export async function lookupClaimAction(formData: FormData) {
  await requireStaff();
  const code = formText(formData.get("code"));
  if (/^LF-/i.test(code)) redirect(`/staff/found-items/${encodeURIComponent(code.toUpperCase())}`);
  if (/^R/i.test(code)) {
    const { data: report } = await (await serverApi()).GET("/lost-reports/lookup", { params: { query: { code } } });
    if (report) redirect(`/staff/reports/${report.report_code}`);
    redirect(`/staff?lookup=${encodeURIComponent(`No report with the code ${code}. Check it with the person.`)}`);
  }
  const { data } = await (await serverApi()).GET("/claims/lookup", { params: { query: { code } } });
  if (data?.claim_id) redirect(`/staff/claims/${data.claim_id}`);
  const message = data?.counter_name
    ? `This claim is for an item at ${data.counter_name}. Send the person there.`
    : `No claim with the code ${code}. Check it with the person.`;
  redirect(`/staff?lookup=${encodeURIComponent(message)}`);
}
