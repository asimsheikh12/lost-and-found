"use client";

import Link from "next/link";
import { useActionState, useEffect, useRef } from "react";
import { button, SignInFields } from "@/components/sign-in-fields";
import { NetworkField, ReportFields } from "@/components/report-fields";
import { CHAT_KEY, SEARCH_TEXT_KEY } from "@/components/report-link";
import { reportAction, type ReportFields as Fields, type ReportFormState } from "./actions";

type Props = { fields: Fields; networks: [string, string][]; today: string; signedIn: boolean };

export function ReportForm({ fields: initial, networks, today, signedIn }: Props) {
  const [state, action, pending] = useActionState<ReportFormState, FormData>(reportAction, {
    stage: signedIn ? "start" : "email",
    email: "",
    fields: initial,
  });
  const { fields } = state;
  const textRef = useRef<HTMLTextAreaElement>(null);

  // Start from what they searched for, without putting it in this page's address.
  useEffect(() => {
    const searched = sessionStorage.getItem(SEARCH_TEXT_KEY);
    sessionStorage.removeItem(SEARCH_TEXT_KEY);
    if (searched && textRef.current && !textRef.current.value) textRef.current.value = searched;
  }, []);

  // The chat is done with, so the next loss starts a new one.
  const sentFromChat = Boolean(state.sentCode && fields.conversation_id);
  useEffect(() => {
    if (sentFromChat) sessionStorage.removeItem(CHAT_KEY);
  }, [sentFromChat]);

  if (state.sentCode) {
    return (
      <section role="status" className="mt-6">
        <h2 className="text-xl font-semibold">Report sent</h2>
        <p className="mt-4 text-sm text-muted-foreground">Your report code</p>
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
    <form action={action} className="mt-6 space-y-4 rounded-2xl border bg-card p-4 sm:p-6">
      {fields.conversation_id ? (
        <input type="hidden" name="conversation_id" value={fields.conversation_id} />
      ) : (
        <p>
          Not sure what to write?{" "}
          <Link href="/" onClick={() => sessionStorage.setItem(SEARCH_TEXT_KEY, textRef.current?.value ?? "")} className="underline">
            Chat with our assistant
          </Link>
        </p>
      )}
      {state.error && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">
          {state.error}{" "}
          {state.limit && (
            <Link href="/me" className="underline">
              See your reports
            </Link>
          )}
        </p>
      )}
      <NetworkField networks={networks} chosen={fields.transit_operator_id} />
      <ReportFields fields={fields} today={today} textRef={textRef} />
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
