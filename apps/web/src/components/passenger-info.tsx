import type { Schemas } from "@repo/api-client";
import { MapPin, MessageSquareText, PackageSearch, ShieldCheck } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";

const STEPS = [
  {
    Icon: PackageSearch,
    title: "Describe it",
    text: "Search for what you lost, or tell us about it and we'll keep checking every new item.",
    tint: "bg-sky text-sky-ink",
    dot: "bg-sky-ink",
  },
  {
    Icon: MessageSquareText,
    title: "Answer a few questions",
    text: "Only the owner knows what we ask about, like what's inside it or written on it.",
    tint: "bg-butter-soft text-foreground",
    dot: "bg-butter text-foreground",
  },
  {
    Icon: ShieldCheck,
    title: "Collect it",
    text: "Bring photo ID to the counter. Staff check it and hand the item over.",
    tint: "bg-leaf-soft text-leaf",
    dot: "bg-leaf",
  },
];

export function SectionTitle({ children, hint }: { children: React.ReactNode; hint?: string }) {
  return (
    <div className="mb-4">
      <h2 className="text-xl font-semibold tracking-tight">{children}</h2>
      {hint && <p className="mt-1 text-sm text-muted-foreground">{hint}</p>}
    </div>
  );
}

export function HowItWorks() {
  return (
    <section className="mt-14">
      <SectionTitle hint="Three steps from losing it to having it back.">How it works</SectionTitle>
      <ol className="grid gap-4 sm:grid-cols-3">
        {STEPS.map(({ Icon, title, text, tint, dot }, i) => (
          <li key={title}>
            <Card className="h-full">
              <CardContent className="flex gap-4 sm:flex-col">
                <span className={cn("relative grid size-11 shrink-0 place-items-center rounded-2xl", tint)}>
                  <Icon className="size-5" />
                  <span className={cn("absolute -top-1.5 -right-1.5 grid size-5 place-items-center rounded-full text-[10px] font-bold text-card", dot)}>{i + 1}</span>
                </span>
                <div>
                  <p className="font-medium">{title}</p>
                  <p className="mt-1 text-muted-foreground">{text}</p>
                </div>
              </CardContent>
            </Card>
          </li>
        ))}
      </ol>
    </section>
  );
}

export function OpenBadge({ status }: { status: string }) {
  const open = status === "Open now";
  return (
    <Badge variant="secondary" className={cn("gap-1.5", open ? "bg-leaf-soft text-leaf" : "bg-muted text-muted-foreground")}>
      <span aria-hidden className={cn("size-1.5 rounded-full", open ? "bg-leaf" : "bg-muted-foreground/60")} />
      {status}
    </Badge>
  );
}

export function Counters({ counters }: { counters: Schemas["ServiceCounterOut"][] }) {
  return (
    <section className="mt-14">
      <SectionTitle hint="Hours may differ on public holidays.">Lost and found counters</SectionTitle>
      <ul className="grid gap-3 sm:grid-cols-2">
        {counters.map((c) => (
          <li key={c.short_code}>
            <Card size="sm">
              <CardContent className="flex items-center gap-3">
                <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-sky text-sky-ink">
                  <MapPin className="size-5" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{c.station_name}</p>
                  <p className="truncate text-muted-foreground">{c.operator_name}</p>
                </div>
                <OpenBadge status={c.open_status} />
              </CardContent>
            </Card>
          </li>
        ))}
      </ul>
    </section>
  );
}
