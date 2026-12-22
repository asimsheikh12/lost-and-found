import { Banner } from "@/components/banner";
import Image from "next/image";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ConfirmButton } from "@/components/confirm-button";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { requireStaff } from "@/lib/staff-session";
import { DISPOSAL_METHODS, STATUS_LABELS } from "../labels";
import { disposeAction, markFoundAction, markMissingAction, resumeClaimsAction, showPhotoAction, startWalkInAction, voidDuplicateAction } from "./actions";
import { BackLink } from "@/components/back-link";

const button = "rounded-lg border border-input bg-card px-4 py-2 font-medium";
const field = "mt-1 w-full rounded-lg border border-input bg-card px-3 py-2";

export default async function StaffItemPage({
  params,
  searchParams,
}: {
  params: Promise<{ ref: string }>;
  searchParams: Promise<{ error?: string }>;
}) {
  const staff = await requireStaff();
  const { ref } = await params;
  const { error } = await searchParams;
  const { data: item, response } = await (await serverApi()).GET("/found-items/{reference_code}", {
    params: { path: { reference_code: ref } },
  });
  if (response.status === 404) notFound();
  if (!item) throw new Error(`Item lookup failed with ${response.status}`);
  const onShelf = item.status === "held" || item.status === "unclaimed";
  const supervisor = staff.role === "supervisor";

  return (
    <div className="py-6">
      <BackLink href="/staff/found-items">Items</BackLink>
      <Banner>
        <p className="font-mono text-sm">{item.reference_code}</p>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">{item.summary}</h1>
        <p className="mt-1">
          {STATUS_LABELS[item.status] ?? item.status} · {item.counter_name}
          {item.shelf_location && <> · {item.shelf_location}</>} · handed in {formatDay(item.handed_in_at)}
        </p>
        {item.destination_name && (
          <p className="mt-1">
            On its way to {item.destination_name}
            {item.sent_at && <>, sent {formatDay(item.sent_at)}</>}
            {item.overdue && <strong className="text-red-700"> · overdue</strong>}
          </p>
        )}
        {item.status_reason && (
          <p className="mt-1">
            Reason: {item.status_reason}
            {item.disposal_method && <> ({DISPOSAL_METHODS[item.disposal_method] ?? item.disposal_method})</>}
            {item.duplicate_of && (
              <>
                {" "}· the record that stays is{" "}
                <Link href={`/staff/found-items/${item.duplicate_of}`} className="font-mono underline">
                  {item.duplicate_of}
                </Link>
              </>
            )}
          </p>
        )}
      </Banner>
      {error && (
        <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-red-900">
          {error}
        </p>
      )}

      {item.claims_paused_since && (
        <div className="mt-6 rounded-lg bg-amber-50 p-4 text-amber-950">
          <p>
            Online claims paused since {formatDay(item.claims_paused_since)}, after many answered claims. Walk-ins can still
            claim at the counter.
          </p>
          {supervisor && (
            <form action={resumeClaimsAction.bind(null, item.reference_code)} className="mt-2">
              <ConfirmButton question="Let passengers claim this item online again?" className={button}>
                Resume online claims
              </ConfirmButton>
            </form>
          )}
        </div>
      )}

      {onShelf && (
        <section className="mt-6">
          {item.missing_since ? (
            <div className="rounded-lg bg-amber-50 p-4 text-amber-950">
              <p>Marked missing since {formatDay(item.missing_since)}. It&apos;s out of search and can&apos;t be handed over or sent.</p>
              <form action={markFoundAction.bind(null, item.reference_code)} className="mt-2">
                <button className={button}>Found it</button>
              </form>
            </div>
          ) : (
            <form action={markMissingAction.bind(null, item.reference_code)}>
              <ConfirmButton question="Mark this item missing from its shelf? It leaves search until you find it." className={button}>
                Can&apos;t find it on the shelf
              </ConfirmButton>
            </form>
          )}
        </section>
      )}

      {(onShelf || item.status === "in_transit") && item.photo_ids.length > 0 && (
        <section className="mt-8">
          <h2 className="text-lg font-semibold">Photos</h2>
          <p className="mt-1 text-sm">
            {item.photo_can_be_public
              ? "Passengers see one photo or none. Pick one with no names, numbers, stickers or damage in it: we ask owners about those. A photo you hide can stay on a passenger's screen for up to 5 minutes."
              : "Passengers never see photos of phones, laptops, wallets or ID documents."}
          </p>
          <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3">
            {item.photo_ids.map((id, i) => {
              const shown = id === item.public_photo_id;
              return (
                <div key={id}>
                  <div className="relative aspect-square overflow-hidden rounded-lg bg-muted">
                    <Image src={`/api/found-items/${item.reference_code}/photos/${id}`} alt={`Photo ${i + 1}`} fill unoptimized className="object-cover" />
                  </div>
                  {shown && <p className="mt-1 text-sm font-medium">Passengers see this one</p>}
                  {item.photo_can_be_public && (
                    <form action={showPhotoAction.bind(null, item.reference_code, shown ? null : id)} className="mt-1">
                      <button aria-label={`${shown ? "Hide" : "Show"} photo ${i + 1} ${shown ? "from" : "to"} passengers`} className="w-full rounded-lg border border-input bg-card px-2 py-2 text-sm font-medium">
                        {shown ? "Hide from passengers" : "Show to passengers"}
                      </button>
                    </form>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      )}

      <section className="mt-8">
        <h2 className="text-lg font-semibold">Open claims ({item.claims.length})</h2>
        <ul className="mt-2 divide-y divide-border rounded-2xl border bg-card px-4 empty:hidden">
          {item.claims.map((c) => (
            <li key={c.id}>
              <Link href={`/staff/claims/${c.id}?from=item`} className="flex justify-between gap-4 py-3">
                <span>
                  <span className="font-mono">{c.claim_code}</span> · {c.claimant}
                </span>
                <span className="text-sm">{c.system_recommendation ?? c.status}</span>
              </Link>
            </li>
          ))}
        </ul>
      </section>

      {(onShelf || item.status === "in_transit") && !item.missing_since && (
        <section className="mt-6">
          <details>
            <summary className="cursor-pointer font-medium">Claim for a walk-in</summary>
            <p className="mt-2 text-sm">
              Only when they have no smartphone or email, online claims are paused, their phone isn&apos;t working and they hadn&apos;t answered, they&apos;ve used their online
              attempts but bring physical proof, or a supervisor is reviewing a disputed rejection.
            </p>
            <form action={startWalkInAction.bind(null, item.reference_code)} className="mt-2 flex gap-2">
              <input name="nominated_collector_name" maxLength={100} placeholder="Someone else collecting? Their name (optional)" aria-label="Name of the person collecting" className={`${field} mt-0 flex-1`} />
              <button className={button}>Start</button>
            </form>
          </details>
        </section>
      )}

      {supervisor && (onShelf || item.overdue) && (
        <section className="mt-8 rounded-2xl border bg-card p-4">
          <h2 className="text-lg font-semibold">Dispose of this item</h2>
          <p className="mt-1 text-sm">Closes its open claims. Can&apos;t be undone.</p>
          <form action={disposeAction.bind(null, item.reference_code)} className="mt-3">
            <label className="block font-medium">
              Method
              <select name="method" required defaultValue={item.overdue ? "other" : ""} className={field}>
                <option value="" disabled>
                  Choose
                </option>
                {Object.entries(DISPOSAL_METHODS).map(([value, label]) => (
                  <option key={value} value={value} disabled={item.overdue && value !== "other"}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="mt-3 block font-medium">
              Reason (staff only)
              <input name="reason" required maxLength={500} placeholder={item.overdue ? "Never arrived" : "Unclaimed for 3 months"} className={field} />
            </label>
            <ConfirmButton danger question="Dispose of this item and close its claims? This can't be undone." className={`${button} mt-3`}>
              Dispose of it
            </ConfirmButton>
          </form>
        </section>
      )}

      {supervisor && onShelf && (
        <section className="mt-6 rounded-2xl border bg-card p-4">
          <h2 className="text-lg font-semibold">Void as a duplicate</h2>
          <p className="mt-1 text-sm">For the same item logged twice. Its claimants are pointed to the record that stays.</p>
          <form action={voidDuplicateAction.bind(null, item.reference_code)} className="mt-3">
            <label className="block font-medium">
              Reference code of the record that stays
              <input name="duplicate_of" required maxLength={40} placeholder="LF-2026-00398" className={`${field} font-mono`} />
            </label>
            <label className="mt-3 block font-medium">
              Reason (staff only)
              <input name="reason" required maxLength={500} placeholder="Logged at two counters" className={field} />
            </label>
            <ConfirmButton danger question="Void this record as a duplicate? This can't be undone." className={`${button} mt-3`}>
              Void as duplicate
            </ConfirmButton>
          </form>
        </section>
      )}
    </div>
  );
}
