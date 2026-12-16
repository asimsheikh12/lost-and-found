import Link from "next/link";
import { COUNTERS, searchItems } from "@/lib/fake-data";
import { formatDay } from "@/lib/format";

const CHIP_WORDS = ["bag", "wallet", "phone", "umbrella", "keys", "bottle", "black", "blue", "red", "brown"];

const text = (value?: string | string[]) => (typeof value === "string" ? value.trim() : "");

export default async function Home({
  searchParams,
}: {
  searchParams: Promise<{ q?: string | string[]; add?: string | string[] }>;
}) {
  const params = await searchParams;
  const q = [text(params.q), text(params.add)].filter(Boolean).join(" ");
  const results = q ? searchItems(q) : [];

  return (
    <>
      {/* A plain form, not next/form: next/form drops the clicked chip's name and value. */}
      <form action="/" className="py-8">
        <h1 className="text-3xl font-semibold">
          <label htmlFor="q">Describe what you lost</label>
        </h1>
        <div className="mt-4 flex gap-2">
          <input
            id="q"
            name="q"
            type="search"
            required
            defaultValue={q}
            placeholder="For example: black wallet"
            className="min-w-0 flex-1 rounded-lg border border-neutral-500 px-4 py-3 text-lg"
          />
          <button type="submit" className="rounded-lg bg-neutral-900 px-5 py-3 text-lg font-medium text-white dark:bg-white dark:text-neutral-900">
            Search
          </button>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {CHIP_WORDS.map((word) => (
            <button
              key={word}
              type="submit"
              name="add"
              value={word}
              formNoValidate
              aria-label={`Add "${word}" to the search`}
              className="rounded-full border border-neutral-500 px-3 py-1 text-sm"
            >
              + {word}
            </button>
          ))}
        </div>
        <p className="mt-3 text-sm text-neutral-600 dark:text-neutral-400">
          Covers the lost and found counters at {COUNTERS.join(", ")}.
        </p>
      </form>

      {q && results.length === 0 && (
        <p>Nothing like that has been handed in yet. Items often arrive later, so check again soon.</p>
      )}

      {results.length > 0 && (
        <>
          <ul className="space-y-3">
            {results.map((item) => (
              <li key={item.reference_code} className="rounded-lg border border-neutral-300 p-4 dark:border-neutral-700">
                <Link href={`/items/${item.reference_code}`} className="font-medium underline">
                  {item.summary}
                </Link>
                <p className="mt-1 text-sm">
                  {item.in_transit_to ? `On its way to ${item.in_transit_to}` : `${item.counter_name} · ${item.open_status}`}
                </p>
                <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">
                  Handed in {formatDay(item.handed_in_on)} · Ref {item.reference_code}
                </p>
              </li>
            ))}
          </ul>
          {results.some((item) => !item.in_transit_to) && (
            <p className="mt-3 text-sm text-neutral-600 dark:text-neutral-400">Hours may differ on public holidays.</p>
          )}
        </>
      )}
    </>
  );
}
