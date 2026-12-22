import { Banner } from "@/components/banner";
import { MapPin } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { Schemas } from "@repo/api-client";
import { AutoRefresh } from "@/components/auto-refresh";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { OpenBadge } from "@/components/passenger-info";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { answersAction, collectorAction, withdrawAction } from "./actions";
import { AnswersForm } from "@/components/answers-form";
import { BackLink } from "@/components/back-link";

type Claim = Schemas["PassengerClaim"];

const CLOSED: Record<string, string> = {
  approved: "Returned. You collected this item, so this claim is finished.",
  rejected: "This claim wasn't approved.",
  withdrawn: "You withdrew this claim.",
  expired_unanswered: "This claim closed because the questions weren't answered in time.",
  expired_no_show: "This claim closed because nobody came to collect the item in time.",
  closed_item_unavailable: "This item has been handed over at the counter.",
};

function GoToCounter({ item, claim }: { item: Claim["item"]; claim: Claim }) {
  if (claim.staff_locating || claim.delayed) return null; // the notice at the top explains
  if (item.in_transit) {
    return <p className="mt-2">On its way to {item.counter_name}. Check back here before you travel.</p>;
  }
  return (
    <div className="mt-4 flex gap-3 rounded-xl bg-muted p-3">
      <MapPin aria-hidden className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
      <div className="min-w-0">
        <p className="flex flex-wrap items-center gap-2 font-medium">
          {item.counter_name} <OpenBadge status={item.open_status} />
        </p>
        <p className="mt-1 text-muted-foreground">{item.location_note}</p>
        {item.map_url && (
          <a href={item.map_url} className={buttonVariants({ variant: "outline", size: "sm", className: "mt-2" })}>
            Open in maps
          </a>
        )}
      </div>
    </div>
  );
}

export default async function ClaimPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const { data: claim, response } = await (await serverApi()).GET("/claims/{claim_id}", {
    params: { path: { claim_id: id } },
  });
  // 401 too: someone else's claim and a signed-out visitor look the same, as "not found".
  if (response.status === 404 || response.status === 401 || response.status === 422) notFound();
  if (!claim) throw new Error(`Claim lookup failed with ${response.status}`);
  const closed =
    claim.status === "approved" && claim.nominated_collector_name
      ? `Returned. ${claim.nominated_collector_name} collected this item for you, so this claim is finished.`
      : CLOSED[claim.status];

  return (
    <article>
      <BackLink href="/me">Your items</BackLink>
      <Banner className="text-sky-ink">
        <p className="text-sm">Your claim code{!closed && ". Show it at the counter."}</p>
        <p className="mt-1 font-mono text-4xl font-semibold tracking-wider text-foreground">{claim.claim_code}</p>
        <p className="mt-2">
          For{" "}
          {claim.status === "approved" || claim.status === "closed_item_unavailable" ? (
            <span className="font-medium">{claim.item.summary}</span> // its page is gone
          ) : (
            <Link href={`/items/${claim.item.reference_code}`} className="font-medium underline">
              {claim.item.summary}
            </Link>
          )}
        </p>
      </Banner>

      {closed && <p className="mt-6 text-lg">{claim.closed_reason ?? closed}</p>}
      {claim.same_item_reference_code && (
        <p className="mt-2">
          <Link href={`/items/${claim.same_item_reference_code}`} className="underline">
            See the item under {claim.same_item_reference_code}
          </Link>{" "}
          and claim it there.
        </p>
      )}
      {(claim.staff_locating || claim.delayed) && (
        <p role="status" className="mt-6 rounded-lg bg-amber-50 p-4 text-amber-950">
          {claim.staff_locating
            ? "Staff are locating this item. Please don't travel to the counter yet. Check back here."
            : `Delayed on its way to ${claim.item.counter_name}. Staff are following it up. Check back here before you travel.`}
        </p>
      )}
      {claim.rejection_reason && <p className="mt-2">{claim.rejection_reason}</p>}
      {claim.help_contact && (
        <p className="mt-2">
          If you think this is wrong, contact the operator&apos;s help line: <strong>{claim.help_contact}</strong>.
        </p>
      )}
      {!closed && claim.proof_requested.length > 0 && (
        <section className="mt-6 rounded-lg bg-amber-50 p-4 text-amber-950">
          <h2 className="text-lg font-semibold">Come back with more proof</h2>
          <ul className="mt-2 list-disc pl-5">
            {claim.proof_requested.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </section>
      )}

      {claim.status === "awaiting_answers" && (
        <Card className="mt-6 text-base"><CardContent>
          <h1 className="text-2xl font-semibold">Answer these questions</h1>
          <p className="mb-4 mt-1">
            Everyone who claims this item answers the same questions.
            {claim.answer_by && <> Answer by {formatDay(claim.answer_by)}, or the claim closes and counts as one of your tries.</>}
          </p>
          <AnswersForm
            questions={claim.questions}
            send={answersAction.bind(null, claim.id)}
            hint="Not sure of an answer? You can still claim. Staff will rely more on your proof."
            submitLabel="Send my answers"
          />
          <form action={withdrawAction.bind(null, claim.id)} className="mt-4">
            <button className="underline">This isn&apos;t mine. Withdraw the claim.</button>
          </form>
        </CardContent></Card>
      )}

      {claim.status === "judging_answers" && (
        <Card className="mt-6 text-base"><CardContent>
          <AutoRefresh seconds={10} />
          <h1 className="text-2xl font-semibold">Checking your answers</h1>
          <p className="mt-1">This usually takes under a minute. You can head to the counter while we do.</p>
          <GoToCounter item={claim.item} claim={claim} />
        </CardContent></Card>
      )}

      {claim.status === "awaiting_staff_decision" && (
        <Card className="mt-6 text-base"><CardContent>
          <h1 className="text-2xl font-semibold">Go to the counter</h1>
          <p className="mt-1">Show staff your claim code. They&apos;ll check your proof and decide.</p>
          {claim.collect_by && (
            <p className="mt-1">
              <strong>Collect by {formatDay(claim.collect_by)}.</strong> If nobody comes by then, the claim closes and counts as
              one of your tries.
            </p>
          )}
          <GoToCounter item={claim.item} claim={claim} />
        </CardContent></Card>
      )}

      {!closed && (
        <Card className="mt-6 text-base"><CardContent>
          <h2 className="text-lg font-semibold">Who will collect</h2>
          <p className="mt-1">
            {claim.nominated_collector_name
              ? `${claim.nominated_collector_name} will collect. Their photo ID must show this name, and they bring the same proof.`
              : "You will. If someone else has to collect, add their name as it appears on their photo ID. For a phone, laptop or wallet, the owner usually has to come."}
          </p>
          <form action={collectorAction.bind(null, claim.id)} className="mt-2 flex gap-2">
            <input
              name="nominated_collector_name"
              maxLength={100}
              defaultValue={claim.nominated_collector_name ?? ""}
              placeholder="Name on their photo ID"
              aria-label="Name of the person collecting"
              className="min-w-0 flex-1 rounded-lg border border-input bg-card px-3 py-2"
            />
            <button className="rounded-lg border border-input bg-card px-4 py-2 font-medium">Save</button>
          </form>
          <p className="mt-1 text-sm text-muted-foreground">Leave it empty and save if you&apos;ll collect it yourself.</p>
        </CardContent></Card>
      )}

      {!closed && (
        <Card className="mt-6 text-base"><CardContent>
          <h2 className="text-lg font-semibold">What to bring</h2>
          <ul className="mt-2 list-disc pl-5">
            {claim.what_to_bring.map((thing) => (
              <li key={thing}>{thing}</li>
            ))}
          </ul>
          <p className="mt-2 text-sm">Your claim code alone isn&apos;t enough. Staff always check the proof.</p>
        </CardContent></Card>
      )}
    </article>
  );
}
