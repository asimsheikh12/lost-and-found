import { Banner } from "@/components/banner";
import Link from "next/link";
import { AutoRefresh } from "@/components/auto-refresh";
import { serverApi } from "@/lib/api";
import { requireStaff } from "@/lib/staff-session";
import { RECOMMENDATION } from "./labels";
import { BackLink } from "@/components/back-link";

export default async function ClaimQueue() {
  await requireStaff();
  const { data: claims, response } = await (await serverApi()).GET("/claims/queue");
  if (!claims) throw new Error(`Claim queue failed with ${response.status}`);

  return (
    <div className="py-6">
      <AutoRefresh seconds={30} />
      <BackLink href="/staff">Staff home</BackLink>
      <Banner>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Claims to decide</h1>
      </Banner>
      {claims.length === 0 && <p className="mt-4">No claims are waiting.</p>}
      <ul className="mt-4 divide-y divide-border rounded-2xl border bg-card">
        {claims.map((c) => (
          <li key={c.id}>
            <Link href={`/staff/claims/${c.id}`} className="block p-4 hover:underline">
              <span className="font-mono">{c.claim_code}</span> · {c.summary ?? c.reference_code}
              <span className="block text-sm text-muted-foreground">
                {c.system_recommendation ? RECOMMENDATION[c.system_recommendation] : "Checking the answers…"}
                {c.proof_requested && " · asked for more proof"}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
