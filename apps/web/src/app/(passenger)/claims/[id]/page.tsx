import Link from "next/link";
import { notFound } from "next/navigation";
import type { Schemas } from "@repo/api-client";
import { AutoRefresh } from "@/components/auto-refresh";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { answersAction, collectorAction, withdrawAction } from "./actions";
import { AnswersForm } from "@/components/answers-form";

type Claim = Schemas["PassengerClaim"];

const CLOSED: Record<string, string> = {
  approved: "Returned. This item was handed over to you.",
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
    <>
      <p className="mt-2">
        {item.counter_name} · {item.open_status}
      </p>
      <p className="mt-1">{item.location_note}</p>
      {item.map_url && (
        <a href={item.map_url} className="mt-2 inline-block underline">
          Open in maps
        </a>
      )}
    </>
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
  const closed = CLOSED[claim.status];

  return (
    <article className="py-8">
      <p className="text-sm text-neutral-600 dark:text-neutral-400">Your claim code</p>
      <p className="font-mono text-4xl font-semibold tracking-wider">{claim.claim_code}</p>
      <p className="mt-2">
        For <Link href={`/items/${claim.item.reference_code}`} className="underline">{claim.item.summary}</Link>
      </p>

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
        <p role="status" className="mt-6 rounded-lg bg-amber-50 p-4 text-amber-950 dark:bg-amber-950 dark:text-amber-100">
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
        <section className="mt-6 rounded-lg bg-amber-50 p-4 text-amber-950 dark:bg-amber-950 dark:text-amber-100">
          <h2 className="text-lg font-semibold">Come back with more proof</h2>
          <ul className="mt-2 list-disc pl-5">
            {claim.proof_requested.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </section>
      )}

      {claim.status === "awaiting_answers" && (
        <section className="mt-8">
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
        </section>
      )}

      {claim.status === "judging_answers" && (
        <section className="mt-8">
          <AutoRefresh seconds={10} />
          <h1 className="text-2xl font-semibold">Checking your answers</h1>
          <p className="mt-1">This usually takes under a minute. You can head to the counter while we do.</p>
          <GoToCounter item={claim.item} claim={claim} />
        </section>
      )}

      {claim.status === "awaiting_staff_decision" && (
        <section className="mt-8">
          <h1 className="text-2xl font-semibold">Go to the counter</h1>
          <p className="mt-1">Show staff your claim code. They&apos;ll check your proof and decide.</p>
          {claim.collect_by && (
            <p className="mt-1">
              <strong>Collect by {formatDay(claim.collect_by)}.</strong> If nobody comes by then, the claim closes and counts as
              one of your tries.
            </p>
          )}
          <GoToCounter item={claim.item} claim={claim} />
        </section>
      )}

      {!closed && (
        <section className="mt-8">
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
              className="min-w-0 flex-1 rounded-lg border border-neutral-500 px-3 py-2"
            />
            <button className="rounded-lg border border-neutral-500 px-4 py-2 font-medium">Save</button>
          </form>
          <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">Leave it empty and save if you&apos;ll collect it yourself.</p>
        </section>
      )}

      {!closed && (
        <section className="mt-8 rounded-lg border border-neutral-300 p-4 dark:border-neutral-700">
          <h2 className="text-lg font-semibold">What to bring</h2>
          <ul className="mt-2 list-disc pl-5">
            {claim.what_to_bring.map((thing) => (
              <li key={thing}>{thing}</li>
            ))}
          </ul>
          <p className="mt-2 text-sm">Your claim code alone isn&apos;t enough. Staff always check the proof.</p>
        </section>
      )}
    </article>
  );
}
