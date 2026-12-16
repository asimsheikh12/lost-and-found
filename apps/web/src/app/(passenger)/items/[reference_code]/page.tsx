import { notFound } from "next/navigation";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { getPassenger } from "@/lib/passenger-session";
import { ClaimForm } from "./claim-form";

export default async function ItemPage({ params }: { params: Promise<{ reference_code: string }> }) {
  const { reference_code } = await params;
  const { data: item, response } = await (await serverApi()).GET("/items/{reference_code}", {
    params: { path: { reference_code } },
  });
  if (response.status === 404) notFound();
  if (!item) throw new Error(`Item lookup failed with ${response.status}`);
  const passenger = await getPassenger();

  return (
    <article className="py-8">
      <p className="text-sm text-neutral-600 dark:text-neutral-400">Ref {item.reference_code}</p>
      <h1 className="mt-1 text-3xl font-semibold">{item.summary}</h1>
      <p className="mt-2">Handed in {formatDay(item.handed_in_at)}</p>

      <section className="mt-8 rounded-lg border border-neutral-300 p-4 dark:border-neutral-700">
        <h2 className="text-lg font-semibold">Where to collect it</h2>
        {item.in_transit ? (
          <p className="mt-2">On its way to {item.counter_name}</p>
        ) : (
          <p className="mt-2">
            {item.counter_name} · {item.open_status}
          </p>
        )}
        <p className="mt-1">{item.location_note}</p>
        {item.map_url && (
          <a href={item.map_url} className="mt-2 inline-block underline">
            Open in maps
          </a>
        )}
        {!item.in_transit && (
          <p className="mt-3 text-sm text-neutral-600 dark:text-neutral-400">Hours may differ on public holidays.</p>
        )}
      </section>

      <ClaimForm referenceCode={item.reference_code} signedIn={passenger !== null} />
    </article>
  );
}
