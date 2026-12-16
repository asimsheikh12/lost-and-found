"use client";

import { useActionState, useState } from "react";
import { claimAction, type ClaimFormState } from "./actions";

const button = "w-full rounded-lg bg-neutral-900 py-3 text-lg font-semibold text-white disabled:opacity-60 dark:bg-white dark:text-neutral-900";
const input = "mt-1 w-full rounded-lg border border-neutral-500 px-3 py-2 text-lg";

/** "This is mine". A passenger who isn't signed in does it here, without leaving the page. */
export function ClaimForm({ referenceCode, signedIn }: { referenceCode: string; signedIn: boolean }) {
  const initial: ClaimFormState = { stage: signedIn ? "start" : "email", email: "" };
  const [state, action, pending] = useActionState(claimAction.bind(null, referenceCode), initial);
  const [showForm, setShowForm] = useState(signedIn);

  return (
    <section className="mt-8">
      {state.error && (
        <p role="alert" className="mb-3 rounded-lg bg-red-50 p-3 text-red-800 dark:bg-red-950 dark:text-red-300">
          {state.error}
        </p>
      )}
      {!showForm ? (
        <button type="button" onClick={() => setShowForm(true)} className={button}>
          This is mine
        </button>
      ) : (
        <form action={action} className="space-y-3">
          {state.stage === "email" && (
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
          )}
          {state.stage === "code" && (
            <>
              <p>We sent a 6-digit code to {state.email}. It works for 10 minutes.</p>
              <label className="block font-medium">
                Code
                <input name="code" inputMode="numeric" autoComplete="one-time-code" required pattern="\s*\d{3}\s*\d{3}\s*" className={input} />
              </label>
              <button disabled={pending} className={button}>
                {pending ? "Checking…" : "Confirm and claim"}
              </button>
              {/* formNoValidate: going back needs no code typed */}
              <button name="restart" value="1" formNoValidate disabled={pending} className="underline">
                Use a different email or send a new code
              </button>
            </>
          )}
          {state.stage === "start" && (
            <button disabled={pending} className={button}>
              {pending ? "Starting your claim…" : "This is mine"}
            </button>
          )}
        </form>
      )}
    </section>
  );
}
