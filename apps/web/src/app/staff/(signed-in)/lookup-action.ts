"use server";

import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { requireStaff } from "@/lib/staff-session";

/** The claim code a claimant shows at the counter, to their claim. */
export async function lookupClaimAction(formData: FormData) {
  await requireStaff();
  const code = formText(formData.get("code"));
  const { data } = await (await serverApi()).GET("/claims/lookup", { params: { query: { code } } });
  if (data?.claim_id) redirect(`/staff/claims/${data.claim_id}`);
  const message = data?.counter_name
    ? `This claim is for an item at ${data.counter_name}. Send the person there.`
    : `No claim with the code ${code}. Check it with the person.`;
  redirect(`/staff?lookup=${encodeURIComponent(message)}`);
}
