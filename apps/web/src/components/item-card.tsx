import Link from "next/link";
import type { Schemas } from "@repo/api-client";
import { formatDay } from "@/lib/format";

/** A found item in a list: search results and the report assistant's. */
export function ItemCard({ item }: { item: Schemas["ItemSummary"] }) {
  return (
    <li className="rounded-lg border border-neutral-300 p-4 dark:border-neutral-700">
      <Link href={`/items/${item.reference_code}`} className="font-medium underline">
        {item.summary}
      </Link>
      <p className="mt-1 text-sm">{item.in_transit ? `On its way to ${item.counter_name}` : `${item.counter_name} · ${item.open_status}`}</p>
      <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">
        Handed in {formatDay(item.handed_in_at)} · Ref {item.reference_code}
      </p>
    </li>
  );
}
