import { Banner } from "@/components/banner";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { Schemas } from "@repo/api-client";
import { AutoRefresh } from "@/components/auto-refresh";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { requireStaff } from "@/lib/staff-session";
import { ID_TYPES, RECOMMENDATION, REJECTION_REASONS, VERDICT } from "../labels";
import { AnswersForm } from "@/components/answers-form";
import {
  approveAction,
  assistedAnswersAction,
  decideWithoutAction,
  rejectAction,
  requestProofAction,
  staffCollectorAction,
  staffReportAction,
  verifyWalkInAction,
  walkInCodeAction,
} from "./actions";
import { ConfirmButton } from "@/components/confirm-button";
import { BackLink } from "@/components/back-link";

const input = "mt-1 w-full rounded-lg border border-input bg-card px-3 py-2";
const box = "mt-6 rounded-2xl border bg-card p-4";
const primary = "mt-3 w-full rounded-lg bg-primary py-3 font-semibold text-primary-foreground";
const secondary = "mt-3 w-full rounded-lg border border-input bg-card py-3 font-semibold";

function ProofBoxes({ items }: { items: Schemas["ProofItem"][] }) {
  return items.map((p) => (
    <label key={p.key} className="mt-1 flex items-start gap-2">
      <input type="checkbox" name="proof" value={`${p.key}|${p.label}`} className="mt-1" />
      {p.label}
    </label>
  ));
}

function Checklist({ claim }: { claim: Schemas["StaffClaim"] }) {
  return (
    <>
      <ProofBoxes items={claim.proof_checklist} />
      <details className="mt-2">
        <summary className="cursor-pointer text-sm">Something valuable inside? Other proof</summary>
        <ProofBoxes items={claim.other_proof} />
      </details>
    </>
  );
}

export default async function StaffClaimPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ error?: string; from?: string; code_sent?: string }>;
}) {
  await requireStaff();
  const [{ id }, { error, from, code_sent: codeSent }] = await Promise.all([params, searchParams]);
  const { data: claim, response } = await (await serverApi()).GET("/staff/claims/{claim_id}", {
    params: { path: { claim_id: id } },
  });
  if (response.status === 404 || response.status === 422) notFound();
  if (!claim) throw new Error(`Claim failed with ${response.status}`);
  const deciding = claim.status === "awaiting_staff_decision";
  const open = ["awaiting_answers", "judging_answers", "awaiting_staff_decision"].includes(claim.status);

  return (
    <div className="py-6">
      <BackLink href="/staff/claims">Claims to decide</BackLink>
      <Banner>
        <h1 className="font-mono text-3xl font-semibold">{claim.claim_code}</h1>
        <p className="mt-1">
          {claim.summary} · Ref {claim.reference_code}
          {claim.shelf_location && ` · ${claim.shelf_location}`}
        </p>
        {claim.assisted && (
          <p className="mt-2 text-sm">
            Claim for a walk-in ·{" "}
            <Link href={`/staff/claims/${claim.id}/slip`} className="underline">
              Print their slip
            </Link>
            {claim.walk_in_account && <> · account {claim.walk_in_account}</>}
          </p>
        )}
        {claim.collect_by && <p className="mt-2 text-sm">Collect by {formatDay(claim.collect_by)}, or the claim closes.</p>}
      </Banner>
      {from === "item" && !claim.assisted && (
        <p className="mt-3 rounded-lg bg-amber-50 p-3 text-amber-900">
          This person hasn&apos;t shown they own this account. The recommendation reflects the account holder&apos;s answers.
        </p>
      )}
      {claim.claimant_flagged && (
        <p className="mt-3 rounded-lg bg-amber-50 p-3 text-amber-900">
          This account is flagged for review after earlier rejected claims. Check the proof carefully.
        </p>
      )}
      {open && claim.nominated_collector_name && (
        <p className="mt-3">
          Someone else is collecting: <strong>{claim.nominated_collector_name}</strong>. Their photo ID must show this name.
        </p>
      )}
      {error && (
        <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-red-800">
          {error}
        </p>
      )}

      {claim.status === "awaiting_answers" && !claim.assisted && <p className="mt-6">Waiting for the claimant to answer the questions.</p>}
      {claim.questions_to_ask.length > 0 && (
        <section className={box}>
          <h2 className="text-lg font-semibold">Read each question out and type the answer</h2>
          <p className="mb-4 mt-1 text-sm">Don&apos;t turn this screen to the person: it shows the hidden details once you send.</p>
          <AnswersForm
            questions={claim.questions_to_ask}
            send={assistedAnswersAction.bind(null, claim.id)}
            hint="If they don't know, tick Not sure. Physical proof decides."
            submitLabel="Send their answers"
          />
        </section>
      )}
      {claim.assisted && open && (
        <section className={box}>
          <h2 className="text-lg font-semibold">Someone else collecting?</h2>
          <form action={staffCollectorAction.bind(null, claim.id)} className="mt-2 flex gap-2">
            <input name="nominated_collector_name" maxLength={100} defaultValue={claim.nominated_collector_name ?? ""} placeholder="Name on their photo ID" aria-label="Name of the person collecting" className="min-w-0 flex-1 rounded-lg border border-input bg-card px-3 py-2" />
            <button className="rounded-lg border border-input bg-card px-4 py-2 font-medium">Save</button>
          </form>
          <h2 className="mt-5 text-lg font-semibold">Their lost report (optional)</h2>
          <p className="mt-1 text-sm">
            {claim.report_code
              ? `Linked to ${claim.report_code}${claim.report_text ? `: "${claim.report_text}"` : ""}. Handing the item over closes it as found.`
              : "If they reported it lost, type the report code so handing the item over closes the report."}
          </p>
          <form action={staffReportAction.bind(null, claim.id)} className="mt-2 flex gap-2">
            <input name="report_code" maxLength={20} defaultValue={claim.report_code ?? ""} placeholder="R-4MX-9TP" aria-label="Report code" autoCapitalize="characters" className="min-w-0 flex-1 rounded-lg border border-input bg-card px-3 py-2 font-mono" />
            <button className="rounded-lg border border-input bg-card px-4 py-2 font-medium">Save report</button>
          </form>
          {!claim.walk_in_account && (
            <>
              <h2 className="mt-5 text-lg font-semibold">Record their account (optional)</h2>
              <p className="mt-1 text-sm">If they have an email, send a code and type the code they read out. This doesn&apos;t sign them in or show them this claim.</p>
              {codeSent ? (
                <>
                  <form action={verifyWalkInAction.bind(null, claim.id)} className="mt-2 flex gap-2">
                    <input type="hidden" name="email" value={codeSent} />
                    <input name="code" required inputMode="numeric" placeholder="6-digit code" aria-label={`Code sent to ${codeSent}`} className="min-w-0 flex-1 rounded-lg border border-input bg-card px-3 py-2 font-mono" />
                    <button className="rounded-lg border border-input bg-card px-4 py-2 font-medium">Check</button>
                  </form>
                  <Link href={`/staff/claims/${claim.id}`} className="mt-2 inline-block text-sm underline">
                    Send a new code or change the email
                  </Link>
                </>
              ) : (
                <form action={walkInCodeAction.bind(null, claim.id)} className="mt-2 flex gap-2">
                  <input name="email" type="email" required placeholder="their@email.com" aria-label="Their email" className="min-w-0 flex-1 rounded-lg border border-input bg-card px-3 py-2" />
                  <button className="rounded-lg border border-input bg-card px-4 py-2 font-medium">Send code</button>
                </form>
              )}
            </>
          )}
        </section>
      )}
      {claim.status === "judging_answers" && (
        <section className={box}>
          <AutoRefresh seconds={10} />
          <p>
            {claim.check_failing
              ? "The automatic check isn't working right now. You don't need to wait for it: compare the answers below with the hidden details, then decide from the proof."
              : "Checking the answers. This usually takes under a minute."}
          </p>
          <form action={decideWithoutAction.bind(null, claim.id)}>
            <button className={secondary}>The person is here: decide without the recommendation</button>
          </form>
        </section>
      )}
      {claim.status === "approved" && (
        <section className={box}>
          <h2 className="text-lg font-semibold">Handed over{claim.collector_name && ` to ${claim.collector_name}`}</h2>
          <p className="mt-1">This claim is finished.</p>
          {claim.decision_reason && (
            <>
              <h3 className="mt-3 font-medium">Proof staff checked</h3>
              <ul className="mt-1 list-disc pl-5">
                {claim.decision_reason.split("; ").map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            </>
          )}
        </section>
      )}
      {claim.status === "rejected" && (
        <p className="mt-6 text-lg">
          Rejected: {claim.rejection_reason}. {claim.decision_reason}
        </p>
      )}

      {claim.answers.length > 0 && (
        <section className={box}>
          <h2 className="text-lg font-semibold">
            {!open ? "Their answers" : claim.system_recommendation ? RECOMMENDATION[claim.system_recommendation] : "Not checked yet"}
          </h2>
          <p className="text-sm text-muted-foreground">
            {claim.system_recommendation === "manual_check"
              ? `These answers weren't checked automatically.${open ? " Compare each one with its hidden detail. You decide, from the proof." : ""}`
              : open
                ? "Advice only. You decide, from the proof."
                : claim.system_recommendation && `The automatic check said: ${RECOMMENDATION[claim.system_recommendation]}.`}
          </p>
          <dl className="mt-3 space-y-3">
            {claim.answers.map((a) => (
              <div key={a.question}>
                <dt className="font-medium">{a.question}</dt>
                <dd>
                  Answer: {a.not_sure ? <em>Not sure</em> : (a.answer ?? "removed")}
                  <span className="block text-sm text-muted-foreground">
                    Hidden detail: {a.hidden_detail ?? "removed"}
                    {a.withdrawn
                      ? " · question gave its answer away, not counted"
                      : a.verdict && ` · ${VERDICT[a.verdict]}${a.reason ? `: ${a.reason}` : ""}`}
                  </span>
                </dd>
              </div>
            ))}
          </dl>
        </section>
      )}

      {deciding && claim.proof_requested.length > 0 && (
        <p className="mt-6">Asked to bring: {claim.proof_requested.join("; ")}</p>
      )}

      {deciding && (
        <>
          <form action={approveAction.bind(null, claim.id)} className={box}>
            <h2 className="text-lg font-semibold">Approve and hand over</h2>
            <p className="mt-1 text-sm">Tick the proof you checked.</p>
            <Checklist claim={claim} />
            <label className="mt-3 block font-medium">
              Collector&apos;s name, as on their photo ID
              <input name="collector_name" required maxLength={100} className={input} />
            </label>
            <label className="mt-3 block font-medium">
              Photo ID
              <select name="collector_id_type" required defaultValue="" className={input}>
                <option value="" disabled>
                  Choose the ID shown
                </option>
                {ID_TYPES.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="mt-3 block font-medium">
              Last 4 digits of the ID number
              <input name="collector_id_last4" required inputMode="numeric" pattern="\d{4}" maxLength={4} className={input} />
            </label>
            <label className="mt-3 block font-medium">
              Reason (optional: the ticked proof is used if empty)
              <textarea name="decision_reason" rows={2} maxLength={500} className={input} />
            </label>
            <ConfirmButton question="Hand the item over to this person? This can't be undone." className={primary}>
              Approve and hand over
            </ConfirmButton>
          </form>

          <form action={requestProofAction.bind(null, claim.id)} className={box}>
            <h2 className="text-lg font-semibold">Come back with more proof</h2>
            <p className="mt-1 text-sm">For someone you believe who is missing a document. The claim stays open.</p>
            <Checklist claim={claim} />
            <ConfirmButton question="Ask them to come back with this proof?" className={secondary}>
              Ask for more proof
            </ConfirmButton>
          </form>

          <form action={rejectAction.bind(null, claim.id)} className={box}>
            <h2 className="text-lg font-semibold">Reject</h2>
            <label className="mt-2 block font-medium">
              Reason the claimant sees
              <select name="rejection_reason_code" required defaultValue="" className={input}>
                <option value="" disabled>
                  Choose a reason
                </option>
                {REJECTION_REASONS.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="mt-3 block font-medium">
              What happened (staff only, never mention hidden details)
              <textarea name="decision_reason" required rows={2} maxLength={500} className={input} />
            </label>
            <ConfirmButton danger question="Reject this claim? It can't be reopened." className={secondary}>
              Reject
            </ConfirmButton>
          </form>
        </>
      )}
    </div>
  );
}
