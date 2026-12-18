import { notFound } from "next/navigation";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { requireStaff } from "@/lib/staff-session";
import { PrintButton } from "@/components/print-button";
import { BackLink } from "@/components/back-link";

/** The walk-in's slip: the claim code and what to bring, so "come back with more proof" reaches
 * someone without a phone. Shows nothing secret: no answers, no hidden details. */
export default async function SlipPage({ params }: { params: Promise<{ id: string }> }) {
  await requireStaff();
  const { id } = await params;
  const { data: claim, response } = await (await serverApi()).GET("/staff/claims/{claim_id}", {
    params: { path: { claim_id: id } },
  });
  if (response.status === 404 || response.status === 422 || (claim && !claim.assisted)) notFound();
  if (!claim) throw new Error(`Claim failed with ${response.status}`);

  return (
    <article className="py-6">
      <BackLink href={`/staff/claims/${id}`}>Claim</BackLink>
      <PrintButton />
      <h1 className="mt-4 text-xl font-semibold">Lost and found claim</h1>
      <p className="mt-4 text-sm">Your claim code</p>
      <p className="font-mono text-4xl font-semibold tracking-wider">{claim.claim_code}</p>
      <p className="mt-4">For: {claim.summary}</p>
      <p className="mt-1">
        Collect at: {claim.counter_name} · phone {claim.counter_phone}
      </p>
      {claim.collect_by && (
        <p className="mt-1 font-semibold">Come back by {formatDay(claim.collect_by)}. After that the claim closes.</p>
      )}
      {claim.nominated_collector_name && <p className="mt-1">Collected by: {claim.nominated_collector_name}, with their own photo ID</p>}
      <h2 className="mt-4 font-semibold">Bring</h2>
      <ul className="list-disc pl-5">
        <li>Your photo ID</li>
        {claim.proof_checklist.map((p) => (
          <li key={p.key}>{p.label}</li>
        ))}
        {claim.proof_requested.map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ul>
      <p className="mt-4 text-sm">Show this code at the counter. The code alone isn&apos;t enough: staff always check the proof. This service is free.</p>
    </article>
  );
}
