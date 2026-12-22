import type { Schemas } from "@repo/api-client";
import { Backpack, ChevronRight, Gem, IdCard, KeyRound, Laptop, type LucideIcon, Milk, Package, Shirt, Smartphone, Truck, Umbrella, Wallet } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { formatDay } from "@/lib/format";
import { OpenBadge } from "./passenger-info";

const ICON: Record<string, LucideIcon> = {
  phone: Smartphone,
  wallet: Wallet,
  bag: Backpack,
  keys: KeyRound,
  id_document: IdCard,
  laptop: Laptop,
  bottle: Milk,
  umbrella: Umbrella,
  clothing: Shirt,
  jewellery: Gem,
};

/** A found item in a list: search results and the report assistant's. */
export function ItemCard({ item }: { item: Schemas["ItemSummary"] }) {
  const Icon = ICON[item.category_slug] ?? Package;
  return (
    <li>
      <Link href={`/items/${item.reference_code}`} className="group block rounded-xl outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
        <Card className="transition-all group-hover:-translate-y-0.5 group-hover:shadow-lg group-hover:shadow-foreground/5 group-hover:ring-sky-ink/30">
          <CardContent className="flex items-center gap-4">
            <span className={`relative grid shrink-0 place-items-center overflow-hidden rounded-2xl bg-accent text-accent-foreground ${item.has_photo ? "size-20" : "size-12"}`}>
              <Icon className="size-6" />
              {/* Over the icon, which shows through if staff have just taken the photo down. */}
              {item.has_photo && <Image src={`/api/items/${item.reference_code}/photo`} alt="" fill unoptimized className="object-cover" />}
            </span>
            <div className="min-w-0 flex-1">
              <p className="font-medium text-base group-hover:text-primary">{item.summary}</p>
              <div className="mt-1.5 flex flex-wrap items-center gap-2 text-muted-foreground">
                {item.in_transit ? (
                  <Badge variant="secondary" className="gap-1">
                    <Truck /> On its way to {item.counter_name}
                  </Badge>
                ) : (
                  <>
                    <span>{item.counter_name}</span>
                    <OpenBadge status={item.open_status} />
                  </>
                )}
              </div>
              <p className="mt-1.5 text-xs text-muted-foreground">
                Handed in {formatDay(item.handed_in_at)} · Ref {item.reference_code}
              </p>
            </div>
            <ChevronRight className="size-5 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:text-primary" />
          </CardContent>
        </Card>
      </Link>
    </li>
  );
}
