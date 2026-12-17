"use client";

import { useActionState, useState } from "react";
import { button, SignInFields } from "@/components/sign-in-fields";
import { claimAction, type ClaimState } from "./actions";

const choice = "block w-full rounded-lg border border-neutral-500 px-4 py-3 text-left disabled:opacity-60";

/** "This is mine". A passenger who isn't signed in does it here, without leaving the page. */
export function ClaimForm({ referenceCode, signedIn }: { referenceCode: string; signedIn: boolean }) {
  const initial: ClaimState = { stage: signedIn ? "start" : "email", email: "" };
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
          {state.stage === "start" && state.reports && (
            <fieldset disabled={pending} className="space-y-3">
              <legend className="text-lg font-semibold">Is this item for one of your reports?</legend>
              <p>If it is, we&apos;ll close the report once you&apos;ve collected the item.</p>
              {state.reports.map((r) => (
                <button key={r.id} name="lost_report_id" value={r.id} className={choice}>
                  <span className="font-medium">Yes, report {r.report_code}</span>
                  <span className="block break-words">{r.text}</span>
                </button>
              ))}
              <button name="lost_report_id" value="none" className={choice}>
                <span className="font-medium">No, it&apos;s something else</span>
              </button>
            </fieldset>
          )}
          {state.stage === "start" && !state.reports && (
            <button disabled={pending} className={button}>
              {pending ? "Starting your claim…" : "This is mine"}
            </button>
          )}
        </form>
      )}
    </section>
  );
}
