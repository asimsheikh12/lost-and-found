import Link from "next/link";
import { ItemCard } from "@/components/item-card";
import { ReportLink } from "@/components/report-link";
import { serverApi } from "@/lib/api";
import { todayInIndia } from "@/lib/format";
import { refusal } from "@/lib/refusal";

const CHIP_WORDS = ["bag", "wallet", "phone", "umbrella", "keys", "bottle", "black", "blue", "red", "brown"];

const filter = "mt-1 w-full rounded-lg border border-neutral-500 px-3 py-2";

const text = (value?: string | string[]) => (typeof value === "string" ? value.trim() : "");

export default async function Home({
  searchParams,
}: {
  searchParams: Promise<Partial<Record<"q" | "add" | "network" | "lost_on", string | string[]>>>;
}) {
  const params = await searchParams;
  const q = [text(params.q), text(params.add)].filter(Boolean).join(" ").slice(0, 200);
  const network = text(params.network);
  const lostOn = text(params.lost_on);
  const api = await serverApi();
  const [search, counters] = await Promise.all([
    q ? api.GET("/search", { params: { query: { q, operator_id: network || undefined, lost_on: lostOn || undefined } } }) : null,
    api.GET("/service-counters"),
  ]);
  const tooMany = search?.response.status === 429;
  const badFilter = search?.response.status === 422; // an address typed or changed by hand
  if (search && !search.data && !tooMany && !badFilter) throw new Error(`Search failed with ${search.response.status}`);
  const results = search?.data ?? [];
  const networks = [...new Map((counters.data ?? []).map((c) => [c.operator_id, c.operator_name]))];
  const stations = (counters.data ?? []).map((c) => c.station_name);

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
        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <label className="text-sm">
            Network (optional)
            <select key={network} name="network" defaultValue={network} className={filter}>
              <option value="">Any network</option>
              {networks.map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label className="text-sm">
            Day you lost it (optional)
            <input key={lostOn} name="lost_on" type="date" max={todayInIndia()} defaultValue={lostOn} className={filter} />
          </label>
        </div>
        {stations.length > 0 && (
          <p className="mt-3 text-sm text-neutral-600 dark:text-neutral-400">
            Covers the lost and found counters at {stations.join(", ")}.
          </p>
        )}
      </form>

      {tooMany && (
        <p role="alert">
          {refusal(search.error).message} Or <ReportLink text={q} network={network} lostOn={lostOn}>tell us about it</ReportLink>, and we&apos;ll check every item against it.
        </p>
      )}

      {badFilter && <p role="alert">Check the network and the day, then search again.</p>}

      {q && !tooMany && !badFilter && results.length === 0 && (
        <p>
          Nothing like that has been handed in yet. Items often arrive later. <ReportLink text={q} network={network} lostOn={lostOn} /> and we&apos;ll check every
          new item against it.
          {(network || lostOn) && (
            <>
              {" "}
              Or{" "}
              <Link href={`/?q=${encodeURIComponent(q)}`} className="font-medium underline">
                search every network and day
              </Link>
              .
            </>
          )}
        </p>
      )}

      {results.length > 0 && (
        <>
          <ul className="space-y-3">
            {results.map((item) => (
              <ItemCard key={item.reference_code} item={item} />
            ))}
          </ul>
          {results.some((item) => !item.in_transit) && (
            <p className="mt-3 text-sm text-neutral-600 dark:text-neutral-400">Hours may differ on public holidays.</p>
          )}
          <p className="mt-6">
            None of these yours? <ReportLink text={q} network={network} lostOn={lostOn} /> and we&apos;ll check every new item against it.
          </p>
        </>
      )}
    </>
  );
}
