"use client";

import { useActionState, useState } from "react";
import { button, SignInFields } from "@/components/sign-in-fields";
import type { SignInState } from "@/lib/sign-in";
import { claimAction } from "./actions";

/** "This is mine". A passenger who isn't signed in does it here, without leaving the page. */
export function ClaimForm({ referenceCode, signedIn }: { referenceCode: string; signedIn: boolean }) {
  const initial: SignInState = { stage: signedIn ? "start" : "email", email: "" };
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
          <SignInFields state={state} pending={pending} confirmLabel="Confirm and claim" />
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
