import { serverApi } from "./api";
import { formText } from "./form";
import { getStrings, refusalText } from "./language";
import { PASSENGER_SESSION_DAYS } from "./passenger-session";
import { keepSession } from "./session";

export type SignInState = { stage: "start" | "email" | "code"; email: string; error?: string };

/** Moves an inline email sign-in one step: email, then the emailed code. Returns `show` (the state
 * to show next) until the visitor is signed in, then the session to carry on with. */
export async function signInStep(
  state: SignInState,
  formData: FormData,
): Promise<{ show: SignInState } | { show?: undefined; sessionId?: string }> {
  if (formData.get("restart")) return { show: { stage: "email", email: state.email } };
  if (state.stage === "email") {
    const email = formText(formData.get("email"));
    const { response, error } = await (await serverApi()).POST("/auth/public/code", { body: { email } });
    if (response.ok) return { show: { stage: "code", email } };
    const message = response.status === 422 ? (await getStrings()).checkEmail : await refusalText(error, response);
    return { show: { stage: "email", email, error: message } };
  }
  if (state.stage === "code") {
    const code = formText(formData.get("code")).replace(/\s/g, "");
    const { data, response } = await (await serverApi()).POST("/auth/public/verify", {
      body: { email: state.email, code },
    });
    const sessionId = data && (await keepSession(response, PASSENGER_SESSION_DAYS * 24 * 60 * 60));
    if (!sessionId) {
      return { show: { ...state, error: (await getStrings()).wrongCode } };
    }
    return { sessionId };
  }
  return {};
}
