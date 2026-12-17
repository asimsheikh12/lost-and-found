"use client";

import { useActionState } from "react";
import { ReportFields } from "@/components/report-fields";
import { button } from "@/components/sign-in-fields";
import { fileWalkInAction, type WalkInState } from "../actions";

export function WalkInForm({ today }: { today: string }) {
  const [state, action, pending] = useActionState<WalkInState, FormData>(fileWalkInAction, {
    fields: { text: "", lost_on: "", lost_location: "" },
  });
  return (
    <form action={action} className="mt-6 space-y-4">
      {state.error && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800 dark:bg-red-950 dark:text-red-300">
          {state.error}
        </p>
      )}
      <ReportFields fields={state.fields} today={today} />
      <p>Read it back to them before you save. It can&apos;t be changed afterwards.</p>
      <button disabled={pending} className={button}>
        {pending ? "Saving…" : "Save the report"}
      </button>
    </form>
  );
}
