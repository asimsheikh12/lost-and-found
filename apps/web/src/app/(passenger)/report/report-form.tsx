"use client";

import Link from "next/link";
import { useActionState, useEffect, useRef } from "react";
import { button, input, SignInFields } from "@/components/sign-in-fields";
import { SEARCH_TEXT_KEY } from "@/components/report-link";
import { reportAction, type ReportFormState } from "./actions";

export function ReportForm({ networks, today, signedIn }: { networks: [string, string][]; today: string; signedIn: boolean }) {
  const [state, action, pending] = useActionState<ReportFormState, FormData>(reportAction, {
    stage: signedIn ? "start" : "email",
    email: "",
    fields: { transit_operator_id: (networks.length === 1 && networks[0]?.[0]) || "", text: "", lost_on: "", lost_location: "" },
  });
  const { fields } = state;
  const textRef = useRef<HTMLTextAreaElement>(null);

  // Start from what they searched for, without putting it in this page's address.
  useEffect(() => {
    const searched = sessionStorage.getItem(SEARCH_TEXT_KEY);
    sessionStorage.removeItem(SEARCH_TEXT_KEY);
    if (searched && textRef.current && !textRef.current.value) textRef.current.value = searched;
  }, []);

  if (state.sentCode) {
    return (
      <section role="status" className="mt-6">
        <h2 className="text-xl font-semibold">Report sent</h2>
        <p className="mt-4 text-sm text-neutral-600 dark:text-neutral-400">Your report code</p>
        <p className="font-mono text-4xl font-semibold tracking-wider">{state.sentCode}</p>
        <p className="mt-4">
          We&apos;re watching for it. You can follow your report on{" "}
          <Link href="/me" className="underline">
            your page
          </Link>
          .
        </p>
      </section>
    );
  }

  return (
    <form action={action} className="mt-6 space-y-4">
      {state.error && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800 dark:bg-red-950 dark:text-red-300">
          {state.error}{" "}
          {state.limit && (
            <Link href="/me" className="underline">
              See your reports
            </Link>
          )}
        </p>
      )}
      <label className="block font-medium">
        Where did you lose it?
        {/* The key remounts the list: React's form reset would put it back on the first option. */}
        <select key={fields.transit_operator_id} name="transit_operator_id" required defaultValue={fields.transit_operator_id} className={input}>
          <option value="" disabled>
            Choose a network
          </option>
          {networks.map(([id, name]) => (
            <option key={id} value={id}>
              {name}
            </option>
          ))}
        </select>
      </label>
      <label className="block font-medium">
        What did you lose?
        <textarea
          ref={textRef}
          name="text"
          required
          minLength={10}
          maxLength={1000}
          rows={5}
          defaultValue={fields.text}
          aria-describedby="text-hint"
          className={input}
        />
      </label>
      <p id="text-hint" className="text-sm text-neutral-600 dark:text-neutral-400">
        Colour, brand, what was inside, any marks or stickers. Hindi or English, both are fine.
      </p>
      <label className="block font-medium">
        When did you lose it?
        <input name="lost_on" type="date" required max={today} defaultValue={fields.lost_on} aria-describedby="date-hint" className={input} />
      </label>
      <p id="date-hint" className="text-sm text-neutral-600 dark:text-neutral-400">
        Not sure? Pick the earliest day it could have been.
      </p>
      <label className="block font-medium">
        Station, line or train (optional)
        <input name="lost_location" maxLength={200} defaultValue={fields.lost_location} className={input} />
      </label>
      <p>Check your report before you send it. It can&apos;t be changed afterwards.</p>
      <SignInFields state={state} pending={pending} confirmLabel="Confirm and send my report" />
      {state.stage === "start" && (
        <button disabled={pending} className={button}>
          {pending ? "Sending…" : "Send my report"}
        </button>
      )}
    </form>
  );
}
