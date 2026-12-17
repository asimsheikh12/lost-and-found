"use server";

import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { getStrings, refusalText } from "@/lib/language";
import { refusal } from "@/lib/passenger-session";
import { signInStep, type SignInState } from "@/lib/sign-in";

const FIELDS = ["transit_operator_id", "text", "lost_on", "lost_location"] as const;
export type ReportFields = Record<(typeof FIELDS)[number], string>;
// React empties a form after its action, so what was typed comes back in `fields`.
export type ReportFormState = SignInState & { fields: ReportFields; sentCode?: string; limit?: boolean };

/** Sends a lost report, signing the passenger in on the way if they aren't yet. */
export async function reportAction(state: ReportFormState, formData: FormData): Promise<ReportFormState> {
  const t = await getStrings();
  const fields = Object.fromEntries(FIELDS.map((name) => [name, formText(formData.get(name))])) as ReportFields;
  const signIn = await signInStep(state, formData);
  if (signIn.show) return { ...signIn.show, fields };

  const { data, error, response } = await (await serverApi(signIn.sessionId)).POST("/lost-reports", { body: fields });
  if (data) return { stage: "start", email: state.email, fields, sentCode: data.report_code };
  if (response.status === 401) return { stage: "email", email: "", fields, error: t.signInAgain };
  const message = response.status === 422 ? t.checkForm : await refusalText(error, response);
  // Signed in by now, so a retry doesn't ask for the used code again.
  return { stage: "start", email: state.email, fields, error: message, limit: refusal(error).code === "open_report_limit" };
}
