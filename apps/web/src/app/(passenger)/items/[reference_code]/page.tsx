import { Banner } from "@/components/banner";
import { MapPin } from "lucide-react";
import Image from "next/image";
import { notFound, redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { getPassenger } from "@/lib/passenger-session";
import { ConfirmButton } from "@/components/confirm-button";
import { OpenBadge } from "@/components/passenger-info";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { notMineAction } from "./actions";
import { ClaimForm } from "./claim-form";
import { BackLink } from "@/components/back-link";

export default async function ItemPage({ params }: { params: Promise<{ reference_code: string }> }) {
  const { reference_code } = await params;
  const api = await serverApi();
  const { data: item, response } = await api.GET("/items/{reference_code}", {
    params: { path: { reference_code } },
  });
  if (response.status === 404) {
    // Handed over, or missing from its shelf: their own claim on it says what happened.
    const { data: claims } = await api.GET("/claims/mine");
    const mine = claims?.find((c) => c.item.reference_code === reference_code);
    if (mine) redirect(`/claims/${mine.id}`);
    notFound();
  }
  if (!item) throw new Error(`Item lookup failed with ${response.status}`);
  const passenger = await getPassenger();
  const unavailable = item.staff_locating || item.delayed;

  return (
    <article>
      <BackLink href="/">Home</BackLink>
      <Banner>
        <p className="text-sm text-sky-ink">Ref {item.reference_code}</p>
        <h1 className="mt-1 text-3xl font-semibold tracking-tight sm:text-4xl">{item.summary}</h1>
        <p className="mt-2">Handed in {formatDay(item.handed_in_at)}</p>
      </Banner>
      {item.has_photo && !unavailable && (
        <div className="relative mt-6 h-72 overflow-hidden rounded-2xl bg-muted">
          <Image src={`/api/items/${item.reference_code}/photo`} alt={`Photo of the item: ${item.summary}`} fill unoptimized className="object-contain" />
        </div>
      )}

      {unavailable && (
        <p role="status" className="mt-6 rounded-lg bg-amber-50 p-4 text-amber-950">
          {item.staff_locating
            ? "Staff are locating this item. Please don't travel to the counter yet. Check back here."
            : `Delayed on its way to ${item.counter_name}. Staff are following it up. Check back here before you travel.`}
        </p>
      )}

      <Card className="mt-8 text-base">
        <CardContent className="flex gap-4">
          <span className="grid size-11 shrink-0 place-items-center rounded-2xl bg-accent text-accent-foreground">
            <MapPin className="size-5" />
          </span>
          <div className="min-w-0 flex-1">
            <h2 className="text-lg font-semibold">Where to collect it</h2>
            {item.in_transit ? (
              <p className="mt-2">On its way to {item.counter_name}</p>
            ) : (
              <p className="mt-2 flex flex-wrap items-center gap-2">
                {item.counter_name} <OpenBadge status={item.open_status} />
              </p>
            )}
            <p className="mt-1 text-muted-foreground">{item.location_note}</p>
            {item.map_url && (
              <a href={item.map_url} className={buttonVariants({ variant: "outline", className: "mt-3" })}>
                Open in maps
              </a>
            )}
            {!item.in_transit && (
              <p className="mt-3 text-sm text-muted-foreground">Hours may differ on public holidays.</p>
            )}
          </div>
        </CardContent>
      </Card>

      {!unavailable && <ClaimForm referenceCode={item.reference_code} signedIn={passenger !== null} />}
      {item.your_match === "possible" && (
        <form action={notMineAction.bind(null, item.reference_code)} className="mt-4">
          <ConfirmButton question="Not yours? We won't match this item with your report again." className="underline">
            This isn&apos;t mine
          </ConfirmButton>
        </form>
      )}
      {item.your_match === "not_mine" && (
        <p className="mt-4">You told us this isn&apos;t yours. We&apos;re still checking new items against your report.</p>
      )}
    </article>
  );
}
