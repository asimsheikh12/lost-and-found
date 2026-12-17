"use client";

import Link from "next/link";
import { useActionState, useEffect, useRef } from "react";
import { useStrings } from "@/components/language-provider";
import { button, input, SignInFields } from "@/components/sign-in-fields";
import { ReportFields } from "@/components/report-fields";
import { SEARCH_TEXT_KEY } from "@/components/report-link";
import { reportAction, type ReportFormState } from "./actions";

export function ReportForm({ networks, today, signedIn }: { networks: [string, string][]; today: string; signedIn: boolean }) {
  const t = useStrings();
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
        <h2 className="text-xl font-semibold">{t.reportSent}</h2>
        <p className="mt-4 text-sm text-neutral-600 dark:text-neutral-400">{t.yourReportCode}</p>
        <p className="font-mono text-4xl font-semibold tracking-wider">{state.sentCode}</p>
        <p className="mt-4">
          {t.watching}{" "}
          <Link href="/me" className="underline">
            {t.followReport}
          </Link>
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
              {t.seeReports}
            </Link>
          )}
        </p>
      )}
      <label className="block font-medium">
        {t.whereLost}
        {/* The key remounts the list: React's form reset would put it back on the first option. */}
        <select key={fields.transit_operator_id} name="transit_operator_id" required defaultValue={fields.transit_operator_id} className={input}>
          <option value="" disabled>
            {t.chooseNetwork}
          </option>
          {networks.map(([id, name]) => (
            <option key={id} value={id}>
              {name}
            </option>
          ))}
        </select>
      </label>
      <ReportFields fields={fields} today={today} textRef={textRef} />
      <p>{t.checkReport}</p>
      <SignInFields state={state} pending={pending} confirmLabel={t.confirmAndSend} />
      {state.stage === "start" && (
        <button disabled={pending} className={button}>
          {pending ? t.sending : t.sendReport}
        </button>
      )}
    </form>
  );
}
