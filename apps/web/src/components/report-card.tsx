"use client";

import type { Schemas } from "@repo/api-client";
import Link from "next/link";
import { useActionState, useEffect } from "react";
import { reportAction, type ReportFormState } from "@/app/(passenger)/report/actions";
import { ReportSent } from "@/components/report-sent";
import { button, SignInFields } from "@/components/sign-in-fields";
import { formatDay } from "@/lib/format";

type Props = {
  draft: Schemas["ReportDraft"];
  chatId: string;
  networks: [id: string, name: string][];
  signedIn: boolean;
  onSent: () => void;
};

/** The finished report in the chat, once the assistant shows it. It follows the draft, so telling
 * the assistant about a mistake corrects it here. */
export function ReportCard({ draft, chatId, networks, signedIn, onSent }: Props) {
  const fields = {
    transit_operator_id: networks.find(([, name]) => name === draft.network)?.[0] ?? "",
    text: draft.english_text ?? "",
    lost_on: draft.lost_on ?? "",
    lost_location: draft.lost_location ?? "",
    conversation_id: chatId,
  };
  const [state, action, pending] = useActionState<ReportFormState, FormData>(reportAction, {
    stage: signedIn ? "start" : "email",
    email: "",
    fields,
  });
  useEffect(() => {
    if (state.sentCode) onSent();
  }, [state.sentCode, onSent]);

  if (state.sentCode) return <ReportSent code={state.sentCode} />;

  const understood = [
    draft.category_slug?.replace("_", " "),
    draft.colour,
    draft.brand,
    ...Object.values(draft.specific_details ?? {}),
  ].filter((x): x is string => Boolean(x));

  const rows = [
    ["What", draft.english_text],
    ["Details", understood.length > 0 ? understood.join(", ") : undefined],
    ["Network", draft.network],
    ["Day", draft.lost_on && formatDay(draft.lost_on)],
    ["Where", draft.lost_location],
  ].filter(([, value]) => value);

  return (
    <form action={action} aria-label="Your lost report" className="space-y-4 rounded-2xl border bg-card p-4">
      {Object.entries(fields).map(([name, value]) => (
        <input key={name} type="hidden" name={name} value={value} />
      ))}
      <h2 className="text-lg font-semibold">Your lost report</h2>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="break-words">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-sm text-muted-foreground">Something wrong? Tell the assistant. A sent report can&apos;t be changed.</p>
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
      <SignInFields state={state} pending={pending} confirmLabel="Send my report" />
      {state.stage === "start" && (
        <button disabled={pending} className={button}>
          {pending ? "Sending…" : "Send my report"}
        </button>
      )}
    </form>
  );
}
