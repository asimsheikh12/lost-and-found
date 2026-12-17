import Link from "next/link";
import { requireStaff } from "@/lib/staff-session";
import { serverApi } from "@/lib/api";
import { formatWait } from "@/lib/format";
import { AutoRefresh } from "@/components/auto-refresh";
import { lookupClaimAction } from "./lookup-action";

export default async function StaffHome({ searchParams }: { searchParams: Promise<{ lookup?: string }> }) {
  const staff = await requireStaff();
  const { lookup } = await searchParams;
  const { data: home, response } = await (await serverApi()).GET("/staff/home");
  if (!home) throw new Error(`Staff home failed with ${response.status}`);

  // Most urgent first.
  const counts = [
    {
      label: "Claims to decide",
      value: home.claims_to_decide,
      note: null,
      href: "/staff/claims",
    },
    {
      label: "Drafts to review",
      value: home.drafts_to_review,
      note: home.drafts_to_review > 0 ? `oldest waiting ${formatWait(home.oldest_draft_waiting_minutes ?? 0)}` : null,
      href: "/staff/drafts",
    },
    {
      label: "Suggested matches",
      value: home.suggested_matches,
      note: null,
      href: "/staff/suggested-matches",
    },
    {
      label: "Transfers arriving",
      value: home.transfers_arriving,
      note: null,
      href: "/staff/transfers",
    },
    {
      label: "Transfers to send",
      value: home.transfers_due,
      note: null,
      href: "/staff/transfers",
    },
  ];

  return (
    <div className="py-6">
      <AutoRefresh seconds={30} />
      {/* Supervisors cover every counter and log nothing themselves. */}
      {staff.role === "counter_staff" && (
        <Link href="/staff/log" className="block w-full rounded-lg bg-neutral-900 py-5 text-center text-xl font-semibold text-white dark:bg-white dark:text-neutral-900">
          Log item
        </Link>
      )}

      <Link href="/staff/reports/new" className="mt-3 block w-full rounded-lg border border-neutral-500 py-3 text-center font-semibold">
        Report for a walk-in
      </Link>

      <form action={lookupClaimAction} className="mt-6">
        <label htmlFor="code" className="font-medium">
          Claim, report or reference code
        </label>
        <div className="mt-1 flex gap-2">
          <input id="code" name="code" required placeholder="C-K7Q-3MP, R-4MX-9TP, LF-2026-00412" autoCapitalize="characters" className="min-w-0 flex-1 rounded-lg border border-neutral-500 px-3 py-2 font-mono text-lg" />
          <button className="rounded-lg border border-neutral-500 px-4 py-2 font-medium">Find</button>
        </div>
        {lookup && (
          <p role="status" className="mt-2">
            {lookup}
          </p>
        )}
      </form>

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
