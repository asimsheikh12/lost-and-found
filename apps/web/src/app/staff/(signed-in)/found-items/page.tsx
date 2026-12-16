import Link from "next/link";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { requireStaff } from "@/lib/staff-session";
import { STATUS_LABELS } from "./labels";

export default async function InventoryPage() {
  await requireStaff();
  const { data: items, response } = await (await serverApi()).GET("/found-items");
  if (!items) throw new Error(`Inventory failed with ${response.status}`);

  return (
    <div className="py-6">
      <h1 className="text-2xl font-semibold">Items</h1>
      <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">On the shelf or on their way here. Missing items come first.</p>
      <ul className="mt-4 divide-y divide-neutral-300 dark:divide-neutral-700">
        {items.map((item) => (
          <li key={item.reference_code}>
            <Link href={`/staff/found-items/${item.reference_code}`} className="flex items-baseline justify-between gap-4 py-3">
              <span>
                <span className="block">{item.summary}</span>
                <span className="text-sm text-neutral-600 dark:text-neutral-400">
                  <span className="font-mono">{item.reference_code}</span>
                  {item.shelf_location && <> · {item.shelf_location}</>} · handed in {formatDay(item.handed_in_at)}
                  {item.open_claims > 0 && <> · {item.open_claims} open {item.open_claims === 1 ? "claim" : "claims"}</>}
                </span>
              </span>
              <span className="shrink-0 text-sm font-medium">
                {item.missing ? (
                  <strong className="text-red-700 dark:text-red-400">Missing</strong>
                ) : item.overdue ? (
                  <strong className="text-red-700 dark:text-red-400">Overdue</strong>
                ) : (
                  (STATUS_LABELS[item.status] ?? item.status)
                )}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
