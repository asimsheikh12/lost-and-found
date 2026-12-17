import Link from "next/link";
import { notFound } from "next/navigation";
import type { Schemas } from "@repo/api-client";
import { AutoRefresh } from "@/components/auto-refresh";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { getStrings } from "@/lib/language";
import type { Strings } from "@/lib/strings/en";
import { answersAction, collectorAction, withdrawAction } from "./actions";
import { AnswersForm } from "@/components/answers-form";

type Claim = Schemas["PassengerClaim"];

function GoToCounter({ item, claim, t }: { item: Claim["item"]; claim: Claim; t: Strings }) {
  if (claim.staff_locating || claim.delayed) return null; // the notice at the top explains
  if (item.in_transit) {
    return <p className="mt-2">{t.onItsWayToCollect(item.counter_name)}</p>;
  }
  return (
    <>
      <p className="mt-2">
        {item.counter_name} · {t.openStatus(item.open_status)}
      </p>
      <p className="mt-1">{item.location_note}</p>
      {item.map_url && (
        <a href={item.map_url} className="mt-2 inline-block underline">
          {t.openInMaps}
        </a>
      )}
    </>
  );
}

export default async function ClaimPage({ params }: { params: Promise<{ id: string }> }) {
  const t = await getStrings();
  const { id } = await params;
  const { data: claim, response } = await (await serverApi()).GET("/claims/{claim_id}", {
    params: { path: { claim_id: id } },
  });
  // 401 too: someone else's claim and a signed-out visitor look the same, as "not found".
  if (response.status === 404 || response.status === 401 || response.status === 422) notFound();
  if (!claim) throw new Error(`Claim lookup failed with ${response.status}`);
  const claimClosed: Record<string, string> = t.claimClosed;
  const closed = claimClosed[claim.status];

  return (
    <article className="py-8">
      <p className="text-sm text-neutral-600 dark:text-neutral-400">{t.yourClaimCode}</p>
      <p className="font-mono text-4xl font-semibold tracking-wider">{claim.claim_code}</p>
      <p className="mt-2">
        {t.claimFor} <Link href={`/items/${claim.item.reference_code}`} className="underline">{claim.item.summary}</Link>
      </p>

      {closed && <p className="mt-6 text-lg">{claim.closed_reason ?? closed}</p>}
      {claim.same_item_reference_code && (
        <p className="mt-2">
          <Link href={`/items/${claim.same_item_reference_code}`} className="underline">
            {t.claimThere(claim.same_item_reference_code)}
          </Link>
        </p>
      )}
      {(claim.staff_locating || claim.delayed) && (
        <p role="status" className="mt-6 rounded-lg bg-amber-50 p-4 text-amber-950 dark:bg-amber-950 dark:text-amber-100">
          {claim.staff_locating ? t.locating : t.delayed(claim.item.counter_name)}
        </p>
      )}
      {claim.rejection_reason && <p className="mt-2">{claim.rejection_reason}</p>}
      {claim.help_contact && (
        <p className="mt-2">
          {t.thinkWrong} <strong>{claim.help_contact}</strong>
        </p>
      )}
      {!closed && claim.proof_requested.length > 0 && (
        <section className="mt-6 rounded-lg bg-amber-50 p-4 text-amber-950 dark:bg-amber-950 dark:text-amber-100">
          <h2 className="text-lg font-semibold">{t.moreProof}</h2>
          <ul className="mt-2 list-disc pl-5">
            {claim.proof_requested.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </section>
      )}

      {claim.status === "awaiting_answers" && (
        <section className="mt-8">
          <h1 className="text-2xl font-semibold">{t.answerTitle}</h1>
          <p className="mb-4 mt-1">
            {t.sameQuestions} {claim.answer_by && t.answerBy(formatDay(claim.answer_by, t.locale))}
          </p>
          <AnswersForm
            questions={claim.questions}
            send={answersAction.bind(null, claim.id)}
            hint={t.notSureHint}
            submitLabel={t.sendAnswers}
          />
          <form action={withdrawAction.bind(null, claim.id)} className="mt-4">
            <button className="underline">{t.withdrawClaim}</button>
          </form>
        </section>
      )}

      {claim.status === "judging_answers" && (
        <section className="mt-8">
          <AutoRefresh seconds={10} />
          <h1 className="text-2xl font-semibold">{t.checkingTitle}</h1>
          <p className="mt-1">{t.checkingHint}</p>
          <GoToCounter item={claim.item} claim={claim} t={t} />
        </section>
      )}

      {claim.status === "awaiting_staff_decision" && (
        <section className="mt-8">
          <h1 className="text-2xl font-semibold">{t.goTitle}</h1>
          <p className="mt-1">{t.goHint}</p>
          {claim.collect_by && (
            <p className="mt-1">
              <strong>{t.collectBy(formatDay(claim.collect_by, t.locale))}</strong> {t.collectByHint}
            </p>
          )}
          <GoToCounter item={claim.item} claim={claim} t={t} />
        </section>
      )}

      {!closed && (
        <section className="mt-8">
          <h2 className="text-lg font-semibold">{t.whoCollects}</h2>
          <p className="mt-1">
            {claim.nominated_collector_name ? t.theyCollect(claim.nominated_collector_name) : t.youCollect}
          </p>
          <form action={collectorAction.bind(null, claim.id)} className="mt-2 flex gap-2">
            <input
              name="nominated_collector_name"
              maxLength={100}
              defaultValue={claim.nominated_collector_name ?? ""}
              placeholder={t.nameOnId}
              aria-label={t.nameOfCollector}
              className="min-w-0 flex-1 rounded-lg border border-neutral-500 px-3 py-2"
            />
            <button className="rounded-lg border border-neutral-500 px-4 py-2 font-medium">{t.save}</button>
          </form>
          <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">{t.collectMyself}</p>
        </section>
      )}

      {!closed && (
        <section className="mt-8 rounded-lg border border-neutral-300 p-4 dark:border-neutral-700">
          <h2 className="text-lg font-semibold">{t.whatToBring}</h2>
          <ul className="mt-2 list-disc pl-5">
            {claim.what_to_bring.map((thing) => (
              <li key={thing}>{thing}</li>
            ))}
          </ul>
          <p className="mt-2 text-sm">{t.codeNotEnough}</p>
        </section>
      )}
    </article>
  );
}
