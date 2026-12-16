import Image from "next/image";
import type { Schemas } from "@repo/api-client";
import { serverApi } from "@/lib/api";
import { requireStaff } from "@/lib/staff-session";
import { formatWait } from "@/lib/format";
import { describeAgainAction, voidDraftAction } from "./actions";
import { ConfirmForm } from "./confirm-form";

const input = "mt-1 w-full rounded-lg border border-neutral-500 px-3 py-2";

type Draft = Schemas["DraftOut"];
type Category = Schemas["CategoryOut"];

export default async function DraftsPage({ searchParams }: { searchParams: Promise<{ code?: string; error?: string }> }) {
  await requireStaff();
  const { code: errorCode, error } = await searchParams;
  const { data, response } = await (await serverApi()).GET("/found-items/drafts");
  if (!data) throw new Error(`Drafts failed with ${response.status}`);
  const { drafts, categories } = data;

  return (
    <div className="py-6">
      <h1 className="text-2xl font-semibold">Drafts to review</h1>
      <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">
        Oldest first. A draft isn&apos;t searchable until you confirm it.
      </p>
      {drafts.length === 0 && <p className="mt-6">No drafts to review.</p>}
      <div className="mt-6 space-y-6">
        {drafts.map((draft) => (
          <DraftCard
            key={draft.reference_code}
            draft={draft}
            categories={categories}
            error={draft.reference_code === errorCode ? error : undefined}
          />
        ))}
      </div>
    </div>
  );
}

function DraftCard({ draft, categories, error }: { draft: Draft; categories: Category[]; error?: string }) {
  const code = draft.reference_code;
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

      {error && (
        <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-800 dark:bg-red-950 dark:text-red-300">
          {error}
        </p>
      )}
      {draft.vision_failed && (
        <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm dark:bg-amber-950">
          The description failed. Fill in the fields yourself, or try the description again.
        </p>
      )}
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
        <div className="grid grid-cols-3 gap-2 self-start md:grid-cols-2">
          {draft.photo_ids.map((id, i) => (
            <div key={id} className="relative aspect-square overflow-hidden rounded-lg bg-neutral-200 dark:bg-neutral-800">
              {/* Through the /api rewrite: the browser sends the session cookie, and each view is logged. */}
              <Image src={`/api/found-items/${code}/photos/${id}`} alt={`Photo ${i + 1}`} fill unoptimized className="object-cover" />
            </div>
          ))}
        </div>

        <ConfirmForm draft={draft} categories={categories} />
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
