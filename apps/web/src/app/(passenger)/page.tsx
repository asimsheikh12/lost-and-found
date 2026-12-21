import { Banner } from "@/components/banner";
import { ArrowRight, Clock, MapPin, Search, ShieldCheck, Sparkles, UserRound } from "lucide-react";
import Link from "next/link";
import { Chat } from "@/components/chat";
import { Counters, HowItWorks } from "@/components/passenger-info";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { serverApi } from "@/lib/api";
import { getPassenger } from "@/lib/passenger-session";
import { cn } from "@/lib/utils";

const ACTIONS = [
  {
    href: "/search",
    title: "Search found items",
    text: "Look through what's been handed in.",
    Icon: Search,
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
    icon: "bg-leaf/15",
    card: "bg-leaf-soft ring-leaf/20",
  },
];

export default async function Home() {
  const [{ data }, passenger] = await Promise.all([(await serverApi()).GET("/service-counters"), getPassenger()]);
  const counters = data ?? [];
  const networks = [...new Map(counters.map((c) => [c.operator_id, c.operator_name]))];
  const openNow = counters.filter((c) => c.open_status === "Open now").length;

  return (
    <>
      {/* On phones, a chat that has started takes over this panel and the welcome text steps aside. */}
      <Banner data-wide className="grid grid-cols-1 items-center gap-5 p-4 sm:gap-8 sm:p-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)] lg:gap-12 lg:p-8 lg:pl-12 max-lg:has-data-started:overflow-visible max-lg:has-data-started:bg-transparent max-lg:has-data-started:p-0">
        <div className="max-lg:group-has-data-started:sr-only">
          <Badge className="mb-4 hidden h-7 gap-1.5 bg-card/70 px-3 text-foreground ring-1 ring-foreground/10 sm:inline-flex">
            <Sparkles /> Metro and railway lost and found
          </Badge>
          <h1 className="text-3xl font-semibold tracking-tight text-balance sm:text-5xl xl:text-6xl">Lost something on the metro or a train?</h1>
          <p className="mt-4 hidden max-w-xl text-lg text-sky-ink sm:block">
            Tell our assistant about it. If it has been handed in, you can claim it. If not, send a report and we&apos;ll check every new item.
          </p>
          <ul className="mt-6 hidden flex-wrap gap-x-6 gap-y-2 text-sm font-medium text-sky-ink sm:flex">
            <li className="flex items-center gap-2">
              <ShieldCheck className="size-4 text-leaf" /> Free, always
            </li>
            {counters.length > 0 && (
              <>
                <li className="flex items-center gap-2">
                  <MapPin className="size-4" /> {counters.length} counters covered
                </li>
                <li className="flex items-center gap-2">
                  <Clock className="size-4" /> {openNow} open now
                </li>
              </>
            )}
          </ul>
        </div>
        <Chat networks={networks} signedIn={passenger !== null} />
      </Banner>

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
      <Counters counters={counters} />
    </>
  );
}
