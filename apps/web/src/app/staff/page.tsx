import Link from "next/link";
import { connection } from "next/server";
import { getStaffHome } from "@/lib/fake-data";
import { formatWait } from "@/lib/format";

export default async function StaffHome() {
  await connection(); // the counts change as staff work, so render per request
  const home = getStaffHome();

  // Most urgent first: a claimant may be standing at the counter.
  const counts = [
    { label: "Claims waiting for a decision", value: home.claims_awaiting_decision },
    {
      label: "Drafts to review",
      value: home.drafts_to_review,
      note: home.drafts_to_review > 0 ? `oldest waiting ${formatWait(home.oldest_draft_waiting_minutes)}` : null,
      href: "/staff/drafts",
    },
    { label: "Suggested matches", value: home.suggested_matches },
    { label: "Transfers to send", value: home.transfers_due },
    { label: "Transfers arriving", value: home.transfers_arriving },
  ];

  return (
    <div className="py-6">
      <Link href="/staff/log" className="block w-full rounded-lg bg-neutral-900 py-5 text-center text-xl font-semibold text-white dark:bg-white dark:text-neutral-900">
        Log item
      </Link>

      <h1 className="mt-8 text-lg font-semibold">Needs attention</h1>
      <ul className="mt-3 divide-y divide-neutral-300 rounded-lg border border-neutral-300 dark:divide-neutral-700 dark:border-neutral-700">
        {counts.map((c) => {
          const row = (
            <>
              <span>
                {c.label}
                {c.note && <span className="block text-sm text-neutral-600 dark:text-neutral-400">{c.note}</span>}
              </span>
              <span className={`text-2xl font-semibold ${c.value === 0 ? "text-neutral-500" : ""}`}>
                {c.value}
                {c.href && <span aria-hidden="true"> ›</span>}
              </span>
            </>
          );
          return (
            <li key={c.label}>
              {c.href ? (
                <Link href={c.href} className="flex items-center justify-between p-4 underline-offset-4 hover:underline">
                  {row}
                </Link>
              ) : (
                <div className="flex items-center justify-between p-4">{row}</div>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
