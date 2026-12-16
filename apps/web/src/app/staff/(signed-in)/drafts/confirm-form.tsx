"use client";

import { useActionState } from "react";
import type { Schemas } from "@repo/api-client";
import { confirmDraftAction } from "./actions";

const input = "mt-1 w-full rounded-lg border border-neutral-500 px-3 py-2";
const unsureInput = "mt-1 w-full rounded-lg border-2 border-amber-600 bg-amber-50 px-3 py-2 dark:bg-amber-950";
const LOW_CONFIDENCE = 0.7; // below this, the field is highlighted for staff to check

type Props = { draft: Schemas["DraftOut"]; categories: Schemas["CategoryOut"][] };

export function ConfirmForm({ draft, categories }: Props) {
  const code = draft.reference_code;
  const [state, formAction, pending] = useActionState(confirmDraftAction.bind(null, code), null);
  // After a refused save, show what staff typed, not the draft: React resets the form after an action.
  const value = (name: string, fallback: string | null) => state?.values[name] ?? fallback ?? "";
  const formKey = JSON.stringify(state?.values ?? null);
  const unsure = (field: "category" | "colour") => (draft.vision_confidence?.[field] ?? 1) < LOW_CONFIDENCE;
  const kinds = Object.fromEntries(draft.hidden_details.map((d) => [d.value, d.detail_kind]));

  return (
    <form key={formKey} action={formAction} className="space-y-3">
      {state?.error && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800 dark:bg-red-950 dark:text-red-300">
          {state.error}
        </p>
      )}
      <div>
        <label htmlFor={`${code}-category`} className="font-medium">
          Category {unsure("category") && <span className="text-sm font-normal text-amber-800 dark:text-amber-300">(check this)</span>}
        </label>
        <select id={`${code}-category`} name="category_slug" required defaultValue={value("category_slug", draft.category_slug)} className={unsure("category") ? unsureInput : input}>
          <option value="" disabled>
            Choose a category
          </option>
          {categories.map((c) => (
            <option key={c.slug} value={c.slug}>
              {c.display_name}
            </option>
          ))}
        </select>
      </div>
      <div>
        <label htmlFor={`${code}-colour`} className="font-medium">
          Colour {unsure("colour") && <span className="text-sm font-normal text-amber-800 dark:text-amber-300">(check this)</span>}
        </label>
        <input id={`${code}-colour`} name="colour" defaultValue={value("colour", draft.colour)} className={unsure("colour") ? unsureInput : input} />
      </div>
      <div>
        <label htmlFor={`${code}-brand`} className="font-medium">
          Brand
        </label>
        <input id={`${code}-brand`} name="brand" defaultValue={value("brand", draft.brand)} className={input} />
      </div>
      <div>
        <label htmlFor={`${code}-summary`} className="font-medium">
          Public summary
        </label>
        <textarea id={`${code}-summary`} name="public_summary" required maxLength={200} rows={2} defaultValue={value("public_summary", draft.public_summary)} className={input} />
      </div>
      <div>
        <label htmlFor={`${code}-found`} className="font-medium">
          Where it was found
        </label>
        <input id={`${code}-found`} name="found_location" required defaultValue={value("found_location", draft.found_location)} className={input} />
      </div>
      <div>
        <label htmlFor={`${code}-shelf`} className="font-medium">
          Shelf
        </label>
        <input id={`${code}-shelf`} name="shelf_location" defaultValue={value("shelf_location", draft.shelf_location)} className={input} />
      </div>
      <div>
        <label htmlFor={`${code}-hidden`} className="font-medium">
          Hidden details <span className="text-sm font-normal text-neutral-600 dark:text-neutral-400">(one per line, never shown to passengers)</span>
        </label>
        <textarea id={`${code}-hidden`} name="hidden_details" rows={3} defaultValue={value("hidden_details", draft.hidden_details.map((d) => d.value).join("\n"))} className={input} />
        <input type="hidden" name="hidden_kinds" value={JSON.stringify(kinds)} />
      </div>
      <button type="submit" disabled={pending} className="w-full rounded-lg bg-neutral-900 py-3 text-lg font-semibold text-white disabled:opacity-60 dark:bg-white dark:text-neutral-900">
        {pending ? "Confirming…" : "Confirm"}
      </button>
    </form>
  );
}
