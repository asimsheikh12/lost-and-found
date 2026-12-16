"use server";

import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { PASSENGER_SESSION_DAYS, refusal } from "@/lib/passenger-session";
import { keepSession } from "@/lib/session";

export type ClaimFormState = { stage: "start" | "email" | "code"; email: string; error?: string };

/** "This is mine", one step at a time: email, then the emailed code, then the claim itself.
 * A signed-in passenger goes straight to the claim. */
export async function claimAction(referenceCode: string, state: ClaimFormState, formData: FormData): Promise<ClaimFormState> {
  let sessionId: string | undefined;
  if (formData.get("restart")) return { stage: "email", email: state.email };
  if (state.stage === "email") {
    const email = formText(formData.get("email"));
    const { response, error } = await (await serverApi()).POST("/auth/public/code", { body: { email } });
    if (response.ok) return { stage: "code", email };
    const message = response.status === 422 ? "Check the email address." : refusal(error).message;
    return { stage: "email", email, error: message };
  }
  if (state.stage === "code") {
    const code = formText(formData.get("code")).replace(/\s/g, "");
    const { data, response } = await (await serverApi()).POST("/auth/public/verify", {
      body: { email: state.email, code },
    });
    sessionId = (data && (await keepSession(response, PASSENGER_SESSION_DAYS * 24 * 60 * 60))) || undefined;
    if (!sessionId) return { ...state, error: "That code is wrong or has expired. Ask for a new one." };
  }

  const { data, error, response } = await (await serverApi(sessionId)).POST("/claims", {
    body: { reference_code: referenceCode },
  });
  if (data) redirect(`/claims/${data.id}`);
  if (response.status === 401) return { stage: "email", email: "", error: "Please sign in again." };
  const refused = refusal(error);
  if (refused.code === "claim_already_open" && refused.claim_id) redirect(`/claims/${refused.claim_id}`);
  return { ...state, error: refused.message };
}
