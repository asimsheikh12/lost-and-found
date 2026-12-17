"use server";

import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { refusal } from "@/lib/passenger-session";
import { signInStep, type SignInState } from "@/lib/sign-in";

/** "This is mine", one step at a time: email, then the emailed code, then the claim itself.
 * A signed-in passenger goes straight to the claim. */
export async function claimAction(referenceCode: string, state: SignInState, formData: FormData): Promise<SignInState> {
  const signIn = await signInStep(state, formData);
  if (signIn.show) return signIn.show;

  const { data, error, response } = await (await serverApi(signIn.sessionId)).POST("/claims", {
    body: { reference_code: referenceCode },
  });
  if (data) redirect(`/claims/${data.id}`);
  if (response.status === 401) return { stage: "email", email: "", error: "Please sign in again." };
  const refused = refusal(error);
  if (refused.code === "claim_already_open" && refused.claim_id) redirect(`/claims/${refused.claim_id}`);
  // Signed in by now, so a retry doesn't ask for the used code again.
  return { stage: "start", email: state.email, error: refused.message };
}

/** "This isn't mine", from a passenger who was alerted. Ends on /me, because an item
 * that's missing or delayed is no longer shown to someone who said it isn't theirs. */
export async function notMineAction(referenceCode: string) {
  const { response } = await (await serverApi()).POST("/items/{reference_code}/not-mine", {
    params: { path: { reference_code: referenceCode } },
  });
  if (!response.ok && response.status !== 404) throw new Error(`"Not mine" failed with ${response.status}`);
  redirect("/me?not_mine=1");
}
