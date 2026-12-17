import Link from "next/link";
import { ReportLink } from "@/components/report-link";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { getStrings } from "@/lib/language";

const text = (value?: string | string[]) => (typeof value === "string" ? value.trim() : "");

export default async function Home({
  searchParams,
}: {
  searchParams: Promise<{ q?: string | string[]; add?: string | string[] }>;
}) {
  const t = await getStrings();
  const params = await searchParams;
  const q = [text(params.q), text(params.add)].filter(Boolean).join(" ").slice(0, 200);
  const api = await serverApi();
  const [search, counters] = await Promise.all([
    q ? api.GET("/search", { params: { query: { q } } }) : null,
    api.GET("/service-counters"),
  ]);
  if (search && !search.data) throw new Error(`Search failed with ${search.response.status}`);
  const results = search?.data ?? [];
  const stations = (counters.data ?? []).map((c) => c.station_name);

  return (
    <>
      {/* A plain form, not next/form: next/form drops the clicked chip's name and value. */}
      <form action="/" className="py-8">
        <h1 className="text-3xl font-semibold">
          <label htmlFor="q">{t.describe}</label>
        </h1>
        <div className="mt-4 flex gap-2">
          <input
            id="q"
            name="q"
            type="search"
            required
            defaultValue={q}
            placeholder={t.searchPlaceholder}
            aria-describedby={t.searchHint && "search-hint"}
            className="min-w-0 flex-1 rounded-lg border border-neutral-500 px-4 py-3 text-lg"
          />
          <button type="submit" className="rounded-lg bg-neutral-900 px-5 py-3 text-lg font-medium text-white dark:bg-white dark:text-neutral-900">
            {t.search}
          </button>
        </div>
        {t.searchHint && (
          <p id="search-hint" className="mt-2 text-sm">
            {t.searchHint}
          </p>
        )}
        <div className="mt-3 flex flex-wrap gap-2">
          {/* The label is in the visitor's language, the word it adds is always the English one. */}
          {Object.entries(t.chips).map(([word, label]) => (
            <button
              key={word}
              type="submit"
              name="add"
              value={word}
              formNoValidate
              aria-label={t.addChip(label)}
              className="rounded-full border border-neutral-500 px-3 py-1 text-sm"
            >
              + {label}
            </button>
          ))}
        </div>
        {stations.length > 0 && (
          <p className="mt-3 text-sm text-neutral-600 dark:text-neutral-400">
            {t.covers(stations.join(", "))}
          </p>
        )}
      </form>

      {q && results.length === 0 && (
        <p>
          {t.nothingYet} <ReportLink text={q} /> {t.andWeCheck}
        </p>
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
                  {item.in_transit ? t.onItsWay(item.counter_name) : `${item.counter_name} · ${t.openStatus(item.open_status)}`}
                </p>
                <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">
                  {t.handedIn(formatDay(item.handed_in_at, t.locale))} · {t.ref} {item.reference_code}
                </p>
              </li>
            ))}
          </ul>
          {results.some((item) => !item.in_transit) && (
            <p className="mt-3 text-sm text-neutral-600 dark:text-neutral-400">{t.holidays}</p>
          )}
          <p className="mt-6">
            {t.noneYours} <ReportLink text={q} /> {t.andWeCheck}
          </p>
        </>
      )}
    </>
  );
}
