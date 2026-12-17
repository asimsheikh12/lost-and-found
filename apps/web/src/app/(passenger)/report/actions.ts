"use server";

import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { refusal } from "@/lib/passenger-session";
import { signInStep, type SignInState } from "@/lib/sign-in";

const FIELDS = ["transit_operator_id", "text", "lost_on", "lost_location", "conversation_id"] as const;
export type ReportFields = Record<(typeof FIELDS)[number], string>;
// React empties a form after its action, so what was typed comes back in `fields`.
export type ReportFormState = SignInState & { fields: ReportFields; sentCode?: string; limit?: boolean };

/** Sends a lost report, signing the passenger in on the way if they aren't yet. */
export async function reportAction(state: ReportFormState, formData: FormData): Promise<ReportFormState> {
  const fields = Object.fromEntries(FIELDS.map((name) => [name, formText(formData.get(name))])) as ReportFields;
  const signIn = await signInStep(state, formData);
  if (signIn.show) return { ...signIn.show, fields };

  const { data, error, response } = await (await serverApi(signIn.sessionId)).POST("/lost-reports", {
    body: { ...fields, conversation_id: fields.conversation_id || null },
  });
  if (data) return { stage: "start", email: state.email, fields, sentCode: data.report_code };
  if (response.status === 401) return { stage: "email", email: "", fields, error: "Please sign in again." };
  const message =
    response.status === 422
      ? "Check the form. The description needs at least 10 characters, and the date can't be in the future."
      : refusal(error).message;
  // Signed in by now, so a retry doesn't ask for the used code again.
  return { stage: "start", email: state.email, fields, error: message, limit: refusal(error).code === "open_report_limit" };
}
