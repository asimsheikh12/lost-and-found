"use client";

import { useActionState } from "react";
import type { Schemas } from "@repo/api-client";
import { answersAction } from "./actions";

type Props = { claimId: string; questions: Schemas["ClaimQuestion"][] };

export function AnswersForm({ claimId, questions }: Props) {
  const ids = questions.map((q) => q.id);
  const [state, action, pending] = useActionState(answersAction.bind(null, claimId, ids), null);

  return (
    // key: React resets a form after an action, so remount it with what was typed.
    <form key={JSON.stringify(state)} action={action} className="space-y-5">
      {state?.error && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800 dark:bg-red-950 dark:text-red-300">
          {state.error}
        </p>
      )}
      {questions.map((q, i) => (
        <fieldset key={q.id}>
          <legend className="font-medium">
            {i + 1}. {q.text}
          </legend>
          <textarea
            name={`answer-${q.id}`}
            aria-label={q.text}
            rows={2}
            maxLength={500}
            defaultValue={state?.values[q.id] ?? ""}
            className="mt-1 w-full rounded-lg border border-neutral-500 px-3 py-2"
          />
          <label className="mt-1 flex items-center gap-2">
            <input type="checkbox" name={`not-sure-${q.id}`} defaultChecked={state?.notSure.includes(q.id)} />
            Not sure
          </label>
        </fieldset>
      ))}
      <p className="text-sm text-neutral-600 dark:text-neutral-400">
        Not sure of an answer? You can still claim. Staff will rely more on your proof.
      </p>
      <button
        disabled={pending}
        className="w-full rounded-lg bg-neutral-900 py-3 text-lg font-semibold text-white disabled:opacity-60 dark:bg-white dark:text-neutral-900"
      >
        {pending ? "Sending…" : "Send my answers"}
      </button>
    </form>
  );
}
