import type { SignInState } from "@/lib/sign-in";
import { useStrings } from "./language-provider";

export const button =
  "w-full rounded-lg bg-neutral-900 py-3 text-lg font-semibold text-white disabled:opacity-60 dark:bg-white dark:text-neutral-900";
export const input = "mt-1 w-full rounded-lg border border-neutral-500 px-3 py-2 text-lg";

/** The email and code steps of a form that signs the visitor in on the way. */
export function SignInFields({ state, pending, confirmLabel }: { state: SignInState; pending: boolean; confirmLabel: string }) {
  const t = useStrings();
  if (state.stage === "email") {
    return (
      <>
        <p>{t.emailIntro}</p>
        <label className="block font-medium">
          {t.yourEmail}
          <input name="email" type="email" required autoComplete="email" defaultValue={state.email} className={input} />
        </label>
        <button disabled={pending} className={button}>
          {pending ? t.sending : t.emailMeACode}
        </button>
      </>
    );
  }
  if (state.stage === "code") {
    return (
      <>
        <p>{t.codeSent(state.email)}</p>
        <label className="block font-medium">
          {t.code}
          <input name="code" inputMode="numeric" autoComplete="one-time-code" required pattern="\s*\d{3}\s*\d{3}\s*" className={input} />
        </label>
        <button disabled={pending} className={button}>
          {pending ? t.checking : confirmLabel}
        </button>
        {/* formNoValidate: going back needs no code typed */}
        <button name="restart" value="1" formNoValidate disabled={pending} className="underline">
          {t.newCode}
        </button>
      </>
    );
  }
  return null;
}
