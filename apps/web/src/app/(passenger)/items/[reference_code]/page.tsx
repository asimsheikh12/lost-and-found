import { notFound } from "next/navigation";
import { getItem } from "@/lib/fake-data";
import { formatDay } from "@/lib/format";

export default async function ItemPage({ params }: { params: Promise<{ reference_code: string }> }) {
  const { reference_code } = await params;
  const item = getItem(reference_code);
  if (!item) notFound();

  return (
    <article className="py-8">
      <p className="text-sm text-neutral-600 dark:text-neutral-400">Ref {item.reference_code}</p>
      <h1 className="mt-1 text-3xl font-semibold">{item.summary}</h1>
      <p className="mt-2">Handed in {formatDay(item.handed_in_on)}</p>

      <section className="mt-8 rounded-lg border border-neutral-300 p-4 dark:border-neutral-700">
        <h2 className="text-lg font-semibold">Where to collect it</h2>
        {item.in_transit_to ? (
          <p className="mt-2">On its way to {item.in_transit_to}</p>
        ) : (
          <p className="mt-2">
            {item.counter_name} · {item.open_status}
          </p>
        )}
        <p className="mt-1">{item.location_note}</p>
        <a href={item.map_url} className="mt-2 inline-block underline">
          Open in maps
        </a>
        {!item.in_transit_to && (
          <p className="mt-3 text-sm text-neutral-600 dark:text-neutral-400">Hours may differ on public holidays.</p>
        )}
      </section>
    </article>
  );
}
