import { ArrowRight, Clock, MapPin, PackageSearch, Plus, Search, ShieldCheck, SlidersHorizontal, Sparkles, UserRound } from "lucide-react";
import Link from "next/link";
import { ItemCard } from "@/components/item-card";
import { Counters, HowItWorks } from "@/components/passenger-info";
import { ReportLink } from "@/components/report-link";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { serverApi } from "@/lib/api";
import { todayInIndia } from "@/lib/format";
import { refusal } from "@/lib/refusal";
import { cn } from "@/lib/utils";

const CHIP_WORDS = ["bag", "wallet", "phone", "umbrella", "keys", "bottle", "black", "blue", "red", "brown"];

const filter = "mt-1.5 h-10 text-foreground w-full rounded-lg border bg-background px-3 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50";

const ACTIONS = [
  {
    href: "/report",
    title: "Tell us what you lost",
    text: "We check every new item against it and email you.",
    Icon: Plus,
    icon: "bg-butter",
    card: "bg-butter-soft ring-butter/40",
  },
  {
    href: "/me",
    title: "Your claims and reports",
    text: "See where things stand and what to bring.",
    Icon: UserRound,
    icon: "bg-cornflower",
    card: "bg-cornflower-soft ring-cornflower/40",
  },
  {
    href: "/help",
    title: "Counters and hours",
    text: "Where to collect, and when they're open.",
    Icon: Clock,
    icon: "bg-sky-ink/15",
    card: "bg-sky ring-sky-ink/15",
  },
];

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

  const counterList = counters.data ?? [];
  const openNow = counterList.filter((c) => c.open_status === "Open now").length;

  return (
    <>
      {/* The welcome section is a pale blue block; after a search it's a plain card, so the results stand out. */}
      <section
        className={cn(
          "relative overflow-hidden rounded-3xl shadow-sm",
          q ? "border bg-card p-4 sm:p-6" : "bg-sky px-5 py-10 sm:px-12 sm:py-16",
        )}
      >
        {!q && (
          <>
            <div aria-hidden className="pointer-events-none absolute -top-24 -right-16 size-80 rounded-full bg-butter/45 blur-3xl" />
            <div aria-hidden className="pointer-events-none absolute -bottom-32 -left-20 size-80 rounded-full bg-card/70 blur-3xl" />
            <Badge className="relative mb-4 gap-1.5 bg-card/70 px-3 py-1 text-foreground ring-1 ring-foreground/10 backdrop-blur">
              <Sparkles /> Metro and railway lost and found
            </Badge>
            <h1 className="relative max-w-2xl text-4xl font-semibold tracking-tight text-balance sm:text-5xl">Lost something on the metro or a train?</h1>
            <p className="relative mt-3 max-w-xl text-lg text-sky-ink">Describe it in your own words. We search every lost and found counter we cover.</p>
          </>
        )}
        {/* A plain form, not next/form: next/form drops the clicked chip's name and value. */}
        <form action="/" className={cn("relative", !q && "mt-8")}>
          <label htmlFor="q" className={cn(q ? "mb-2 block text-sm font-medium" : "sr-only")}>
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
              className="h-14 rounded-2xl border-0 bg-card pr-28 pl-12 text-base shadow-md shadow-foreground/5 md:text-base dark:bg-card"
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
                className={cn("rounded-full", !q && "border-foreground/10 bg-card/60 backdrop-blur hover:bg-card dark:bg-card/40")}
              >
                + {word}
              </Button>
            ))}
          </div>
          <details open={Boolean(network || lostOn)} className="group mt-4 text-sm">
            <summary className={cn("inline-flex cursor-pointer list-none items-center gap-2 font-medium", q ? "text-muted-foreground hover:text-foreground" : "text-sky-ink hover:text-foreground")}>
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
        {!q && (
          <ul className="relative mt-8 flex flex-wrap gap-x-6 gap-y-2 text-sm font-medium text-sky-ink">
            <li className="flex items-center gap-2">
              <ShieldCheck className="size-4 text-leaf" /> Free, always
            </li>
            {stations.length > 0 && (
              <li className="flex items-center gap-2" title={stations.join(", ")}>
                <MapPin className="size-4" /> {stations.length} counters covered
              </li>
            )}
            <li className="flex items-center gap-2">
              <Clock className="size-4" /> {openNow} open now
            </li>
          </ul>
        )}
      </section>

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
                <Link href={`/?q=${encodeURIComponent(q)}`} className={buttonVariants({ variant: "outline", size: "lg" })}>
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

      {!q && (
        <>
          <ul className="mt-6 grid gap-4 sm:grid-cols-3">
            {ACTIONS.map(({ href, title, text, Icon, icon, card }) => (
              <li key={href}>
                <Link href={href} className="group block h-full rounded-xl outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
                  <Card className={cn("h-full transition-all group-hover:-translate-y-0.5 group-hover:shadow-lg", card)}>
                    <CardContent className="flex items-start gap-4 sm:flex-col">
                      <span className={cn("grid size-11 shrink-0 place-items-center rounded-2xl text-foreground", icon)}>
                        <Icon className="size-5" />
                      </span>
                      <div>
                        <p className="flex items-center gap-1.5 text-base font-medium">
                          {title} <ArrowRight className="size-4 transition-transform group-hover:translate-x-0.5" />
                        </p>
                        <p className="mt-1 text-foreground/80">{text}</p>
                      </div>
                    </CardContent>
                  </Card>
                </Link>
              </li>
            ))}
          </ul>
          <HowItWorks />
          <Counters counters={counterList} />
        </>
      )}
    </>
  );
}
