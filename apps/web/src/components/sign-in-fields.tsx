import type { SignInState } from "@/lib/sign-in";

export const button =
  "w-full rounded-lg bg-neutral-900 py-3 text-lg font-semibold text-white disabled:opacity-60 dark:bg-white dark:text-neutral-900";
export const input = "mt-1 w-full rounded-lg border border-neutral-500 px-3 py-2 text-lg";

/** The email and code steps of a form that signs the visitor in on the way. */
export function SignInFields({ state, pending, confirmLabel }: { state: SignInState; pending: boolean; confirmLabel: string }) {
  if (state.stage === "email") {
    return (
      <>
        <p>We&apos;ll email you a code to confirm it&apos;s you. You&apos;ll stay on this page.</p>
        <label className="block font-medium">
          Your email
          <input name="email" type="email" required autoComplete="email" defaultValue={state.email} className={input} />
        </label>
        <button disabled={pending} className={button}>
          {pending ? "Sending…" : "Email me a code"}
        </button>
      </>
    );
  }
  if (state.stage === "code") {
    return (
      <>
        <p>We sent a 6-digit code to {state.email}. It works for 10 minutes.</p>
        <label className="block font-medium">
          Code
          <input name="code" inputMode="numeric" autoComplete="one-time-code" required pattern="\s*\d{3}\s*\d{3}\s*" className={input} />
        </label>
        <button disabled={pending} className={button}>
          {pending ? "Checking…" : confirmLabel}
        </button>
        {/* formNoValidate: going back needs no code typed */}
        <button name="restart" value="1" formNoValidate disabled={pending} className="underline">
          Use a different email or send a new code
        </button>
      </>
    );
  }
  return null;
}
