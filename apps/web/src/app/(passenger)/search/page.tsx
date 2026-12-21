import { Banner } from "@/components/banner";
import { PackageSearch, Search, SlidersHorizontal } from "lucide-react";
import Link from "next/link";
import { ItemCard } from "@/components/item-card";
import { ReportLink } from "@/components/report-link";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { serverApi } from "@/lib/api";
import { todayInIndia } from "@/lib/format";
import { refusal } from "@/lib/refusal";

export const metadata = { title: "Search · Lost and found" };

const CHIP_WORDS = ["bag", "wallet", "phone", "umbrella", "keys", "bottle", "black", "blue", "red", "brown"];

const filter = "mt-1.5 h-10 text-foreground w-full rounded-lg border bg-background px-3 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50";

const text = (value?: string | string[]) => (typeof value === "string" ? value.trim() : "");

export default async function SearchPage({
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
  return (
    <>
      <Banner>
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Search found items</h1>
        {/* A plain form, not next/form: next/form drops the clicked chip's name and value. */}
        <form action="/search" className="mt-4">
          <label htmlFor="q" className="mb-2 block text-sm font-medium">
            Describe what you lost
          </label>
          <div className="relative">
            <Search aria-hidden className="pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2 text-muted-foreground" />
            <Input
              id="q"
              name="q"
              type="search"
              required
              defaultValue={q}
              placeholder="e.g. black wallet"
              className="h-14 rounded-2xl border-0 bg-card pr-28 pl-12 text-base shadow-md shadow-foreground/5 md:text-base"
            />
            <Button type="submit" size="lg" className="absolute top-2 right-2 h-10 rounded-xl px-5">
              Search
            </Button>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            {CHIP_WORDS.map((word) => (
              <Button
                key={word}
                type="submit"
                name="add"
                value={word}
                formNoValidate
                variant="outline"
                size="sm"
                aria-label={`Add "${word}" to the search`}
                className="rounded-full border-foreground/10 bg-card/60 hover:bg-card"
              >
                + {word}
              </Button>
            ))}
          </div>
          <details open={Boolean(network || lostOn)} className="group mt-4 text-sm">
            <summary className="inline-flex cursor-pointer list-none items-center gap-2 font-medium text-sky-ink hover:text-foreground">
              <SlidersHorizontal className="size-4" /> Narrow by network or day
            </summary>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <label>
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
              <label>
                Day you lost it (optional)
                <input key={lostOn} name="lost_on" type="date" max={todayInIndia()} defaultValue={lostOn} className={filter} />
              </label>
            </div>
          </details>
        </form>
      </Banner>

      {tooMany && (
        <Alert className="mt-6">
          <AlertDescription>
            {refusal(search.error).message} Or <ReportLink text={q} network={network} lostOn={lostOn}>tell us about it</ReportLink>, and we&apos;ll check every item against it.
          </AlertDescription>
        </Alert>
      )}

      {badFilter && (
        <Alert variant="destructive" className="mt-6">
          <AlertDescription>Check the network and the day, then search again.</AlertDescription>
        </Alert>
      )}

      {q && !tooMany && !badFilter && results.length === 0 && (
        <Card className="mt-6">
          <CardContent className="flex flex-col items-center py-8 text-center">
            <span className="grid size-14 place-items-center rounded-2xl bg-accent text-accent-foreground">
              <PackageSearch className="size-7" />
            </span>
            <p className="mt-4 text-lg font-medium">Nothing like that has been handed in yet</p>
            <p className="mt-1 max-w-md text-muted-foreground">Items often arrive a day or two later. Tell us about it and we&apos;ll check every new item against it.</p>
            <div className="mt-5 flex flex-wrap justify-center gap-2">
              <ReportLink text={q} network={network} lostOn={lostOn} className={buttonVariants({ size: "lg" })}>
                Tell us about it
              </ReportLink>
              {(network || lostOn) && (
                <Link href={`/search?q=${encodeURIComponent(q)}`} className={buttonVariants({ variant: "outline", size: "lg" })}>
                  Search every network and day
                </Link>
              )}
            </div>
          </CardContent>
        </Card>
      )}

      {results.length > 0 && (
        <section className="mt-8">
          <p className="mb-3 text-sm text-muted-foreground">
            {results.length} {results.length === 1 ? "item" : "items"} that may be yours
          </p>
          <ul className="space-y-3">
            {results.map((item) => (
              <ItemCard key={item.reference_code} item={item} />
            ))}
          </ul>
          {results.some((item) => !item.in_transit) && <p className="mt-3 text-sm text-muted-foreground">Hours may differ on public holidays.</p>}
          <Card className="mt-6 bg-butter-soft ring-butter/40">
            <CardContent className="flex flex-col items-start justify-between gap-3 sm:flex-row sm:items-center">
              <p>
                <span className="font-medium">None of these yours?</span> <span className="text-muted-foreground">We&apos;ll check every new item for you.</span>
              </p>
              <ReportLink text={q} network={network} lostOn={lostOn} className={buttonVariants()}>
                Tell us about it
              </ReportLink>
            </CardContent>
          </Card>
        </section>
      )}
    </>
  );
}
