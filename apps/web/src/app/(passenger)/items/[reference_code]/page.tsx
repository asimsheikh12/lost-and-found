import { notFound } from "next/navigation";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { getStrings } from "@/lib/language";
import { getPassenger } from "@/lib/passenger-session";
import { ConfirmButton } from "@/components/confirm-button";
import { notMineAction } from "./actions";
import { ClaimForm } from "./claim-form";

export default async function ItemPage({ params }: { params: Promise<{ reference_code: string }> }) {
  const t = await getStrings();
  const { reference_code } = await params;
  const { data: item, response } = await (await serverApi()).GET("/items/{reference_code}", {
    params: { path: { reference_code } },
  });
  if (response.status === 404) notFound();
  if (!item) throw new Error(`Item lookup failed with ${response.status}`);
  const passenger = await getPassenger();
  const unavailable = item.staff_locating || item.delayed;

  return (
    <article className="py-8">
      <p className="text-sm text-neutral-600 dark:text-neutral-400">{t.ref} {item.reference_code}</p>
      <h1 className="mt-1 text-3xl font-semibold">{item.summary}</h1>
      <p className="mt-2">{t.handedIn(formatDay(item.handed_in_at, t.locale))}</p>

      {unavailable && (
        <p role="status" className="mt-6 rounded-lg bg-amber-50 p-4 text-amber-950 dark:bg-amber-950 dark:text-amber-100">
          {item.staff_locating ? t.locating : t.delayed(item.counter_name)}
        </p>
      )}

      <section className="mt-8 rounded-lg border border-neutral-300 p-4 dark:border-neutral-700">
        <h2 className="text-lg font-semibold">{t.whereToCollect}</h2>
        {item.in_transit ? (
          <p className="mt-2">{t.onItsWay(item.counter_name)}</p>
        ) : (
          <p className="mt-2">
            {item.counter_name} · {t.openStatus(item.open_status)}
          </p>
        )}
        <p className="mt-1">{item.location_note}</p>
        {item.map_url && (
          <a href={item.map_url} className="mt-2 inline-block underline">
            {t.openInMaps}
          </a>
        )}
        {!item.in_transit && (
          <p className="mt-3 text-sm text-neutral-600 dark:text-neutral-400">{t.holidays}</p>
        )}
      </section>

      {!unavailable && <ClaimForm referenceCode={item.reference_code} signedIn={passenger !== null} />}
      {item.your_match === "possible" && (
        <form action={notMineAction.bind(null, item.reference_code)} className="mt-4">
          <ConfirmButton question={t.notMineQuestion} className="underline">
            {t.notMine}
          </ConfirmButton>
        </form>
      )}
      {item.your_match === "not_mine" && (
        <p className="mt-4">{t.saidNotMine}</p>
      )}
    </article>
  );
}
