import { connection } from "next/server";
import { CATEGORIES, listDrafts, type DraftView } from "@/lib/fake-data";
import { formatWait } from "@/lib/format";
import { confirmDraftAction, describeAgainAction, voidDraftAction } from "./actions";

const input = "mt-1 w-full rounded-lg border border-neutral-500 px-3 py-2";
const unsureInput = "mt-1 w-full rounded-lg border-2 border-amber-600 bg-amber-50 px-3 py-2 dark:bg-amber-950";

export default async function DraftsPage() {
  await connection(); // drafts change as staff confirm them
  const drafts = listDrafts();

  return (
    <div className="py-6">
      <h1 className="text-2xl font-semibold">Drafts to review</h1>
      <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">
        Oldest first. A draft isn&apos;t searchable until you confirm it.
      </p>
      {drafts.length === 0 && <p className="mt-6">No drafts to review.</p>}
      <div className="mt-6 space-y-6">
        {drafts.map((draft) => (
          <DraftCard key={draft.reference_code} draft={draft} />
        ))}
      </div>
    </div>
  );
}

function DraftCard({ draft }: { draft: DraftView }) {
  const code = draft.reference_code;
  const unsure = (field: "category" | "colour") => draft.low_confidence.includes(field);
  const title = (
    <h2 id={`${code}-title`} className="text-xl font-semibold">
      {code}{" "}
      <span className="text-sm font-normal text-neutral-600 dark:text-neutral-400">logged {formatWait(draft.waiting_minutes)} ago</span>
    </h2>
  );

  if (draft.is_describing) {
    return (
      <section aria-labelledby={`${code}-title`} className="rounded-lg border border-neutral-300 p-4 dark:border-neutral-700">
        {title}
        <p className="mt-2">Describing again from the photos. This usually takes under a minute. Reload the page to check.</p>
      </section>
    );
  }

  return (
    <section aria-labelledby={`${code}-title`} className="rounded-lg border border-neutral-300 p-4 dark:border-neutral-700">
      {title}

      {draft.has_redaction_warning && (
        <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm dark:bg-amber-950">
          The summary was rebuilt because it mentioned a hidden detail. Check that it gives nothing away.
        </p>
      )}
      {draft.duplicate_of && (
        <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm dark:bg-amber-950">
          A photo looks the same as {draft.duplicate_of}. If it&apos;s the same item, void this draft.
        </p>
      )}

      <div className="mt-4 grid gap-4 md:grid-cols-2">
        {/* shortcut: grey boxes instead of photos, show GET /found-items/{reference_code}/photos/{id} once the API exists */}
        <div className="grid grid-cols-3 gap-2 self-start md:grid-cols-2">
          {Array.from({ length: draft.photo_count }, (_, i) => (
            <div key={i} role="img" aria-label={`Photo ${i + 1}`} className="aspect-square rounded-lg bg-neutral-200 dark:bg-neutral-800" />
          ))}
        </div>

        <form action={confirmDraftAction.bind(null, code)} className="space-y-3">
          <div>
            <label htmlFor={`${code}-category`} className="font-medium">
              Category {unsure("category") && <span className="text-sm font-normal text-amber-800 dark:text-amber-300">(check this)</span>}
            </label>
            <select id={`${code}-category`} name="category_slug" required defaultValue={draft.category_slug ?? ""} className={unsure("category") ? unsureInput : input}>
              <option value="" disabled>
                Choose a category
              </option>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor={`${code}-colour`} className="font-medium">
              Colour {unsure("colour") && <span className="text-sm font-normal text-amber-800 dark:text-amber-300">(check this)</span>}
            </label>
            <input id={`${code}-colour`} name="colour" defaultValue={draft.colour ?? ""} className={unsure("colour") ? unsureInput : input} />
          </div>
          <div>
            <label htmlFor={`${code}-brand`} className="font-medium">
              Brand
            </label>
            <input id={`${code}-brand`} name="brand" defaultValue={draft.brand ?? ""} className={input} />
          </div>
          <div>
            <label htmlFor={`${code}-summary`} className="font-medium">
              Public summary
            </label>
            <textarea id={`${code}-summary`} name="public_summary" required maxLength={200} rows={2} defaultValue={draft.public_summary} className={input} />
          </div>
          <div>
            <label htmlFor={`${code}-found`} className="font-medium">
              Where it was found
            </label>
            <input id={`${code}-found`} name="found_location" required defaultValue={draft.found_location ?? ""} className={input} />
          </div>
          <div>
            <label htmlFor={`${code}-shelf`} className="font-medium">
              Shelf
            </label>
            <input id={`${code}-shelf`} name="shelf_location" defaultValue={draft.shelf_location ?? ""} className={input} />
          </div>
          <div>
            <label htmlFor={`${code}-hidden`} className="font-medium">
              Hidden details <span className="text-sm font-normal text-neutral-600 dark:text-neutral-400">(one per line, never shown to passengers)</span>
            </label>
            <textarea id={`${code}-hidden`} name="hidden_details" rows={3} defaultValue={draft.hidden_details.join("\n")} className={input} />
          </div>
          <button type="submit" className="w-full rounded-lg bg-neutral-900 py-3 text-lg font-semibold text-white dark:bg-white dark:text-neutral-900">
            Confirm
          </button>
        </form>
      </div>

      <div className="mt-4 space-y-3 border-t border-neutral-300 pt-4 dark:border-neutral-700">
        <details>
          <summary className="cursor-pointer font-medium">Try the description again</summary>
          <form action={describeAgainAction.bind(null, code)} className="mt-3 space-y-2">
            <p className="text-sm">The fields are filled in again from the photos. Changes you haven&apos;t confirmed will be lost.</p>
            <button type="submit" className="w-full rounded-lg border border-neutral-500 py-2 font-medium">
              Describe {code} again
            </button>
          </form>
        </details>
        <details>
          <summary className="cursor-pointer font-medium text-red-700 dark:text-red-400">Void this draft</summary>
          <form action={voidDraftAction.bind(null, code)} className="mt-3 space-y-2">
            <label htmlFor={`${code}-reason`} className="block font-medium">
              Why? <span className="text-sm font-normal text-neutral-600 dark:text-neutral-400">(staff only)</span>
            </label>
            <input
              id={`${code}-reason`}
              name="reason"
              required
              maxLength={500}
              defaultValue={draft.duplicate_of ? `Duplicate of ${draft.duplicate_of}` : ""}
              className={input}
            />
            <p className="text-sm">Voiding can&apos;t be undone. The item will never be searchable.</p>
            <button type="submit" className="w-full rounded-lg bg-red-700 py-2 font-semibold text-white">
              Void {code}
            </button>
          </form>
        </details>
      </div>
    </section>
  );
}
