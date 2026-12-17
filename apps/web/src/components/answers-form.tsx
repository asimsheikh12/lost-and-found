"use client";

import { useActionState } from "react";
import { useStrings } from "./language-provider";

export type AnswersState = { error: string; values: Record<string, string>; notSure: string[] } | null;
type SendAnswers = (questionIds: string[], previous: AnswersState, formData: FormData) => Promise<AnswersState>;
type Props = { questions: { id: string; text: string }[]; send: SendAnswers; hint: string; submitLabel: string };

/** One answer box and a "Not sure" box per question. The passenger's own claim and a walk-in's
 * claim typed by staff both use it, each with its own server action. */
export function AnswersForm({ questions, send, hint, submitLabel }: Props) {
  const t = useStrings();
  const ids = questions.map((q) => q.id);
  const [state, action, pending] = useActionState(send.bind(null, ids), null);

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
            {t.notSure}
          </label>
        </fieldset>
      ))}
      <p className="text-sm text-neutral-600 dark:text-neutral-400">{hint}</p>
      <button
        disabled={pending}
        className="w-full rounded-lg bg-neutral-900 py-3 text-lg font-semibold text-white disabled:opacity-60 dark:bg-white dark:text-neutral-900"
      >
        {pending ? t.sending : submitLabel}
      </button>
    </form>
  );
}
