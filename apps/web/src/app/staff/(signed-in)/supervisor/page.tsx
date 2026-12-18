import Link from "next/link";
import { notFound } from "next/navigation";
import { ConfirmButton } from "@/components/confirm-button";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { requireStaff } from "@/lib/staff-session";
import { RECOMMENDATION } from "../claims/labels";
import { clearFlagAction, deactivateAction } from "./actions";
import { BackLink } from "@/components/back-link";

const button = "rounded-lg border border-input bg-card px-3 py-1 text-sm font-medium";
const muted = "text-sm text-muted-foreground";

// One list on the page: a heading with its count, then rows, or a line saying it's empty.
function Section<T>({ title, rows, children }: { title: string; rows: T[]; children: (row: T) => React.ReactNode }) {
  return (
    <section className="mt-8">
      <h2 className="text-lg font-semibold">
        {title} ({rows.length})
      </h2>
      {rows.length === 0 ? (
        <p className={muted}>Nothing here.</p>
      ) : (
        <ul className="divide-y divide-border">{rows.map(children)}</ul>
      )}
    </section>
  );
}

const MESSAGE: Record<string, string> = {
  match_found: "possible match",
  match_closed: "match no longer available",
  claim_update: "claim update",
  claim_reminder: "claim reminder",
  item_moved: "item moved",
  item_ready: "item ready",
  report_expiring: "report closing soon",
  report_expired: "report closed",
};

// Hours under two days read better as hours.
const wait = (hours: number) => (hours < 48 ? `${Math.round(hours)} hours` : `${Math.round(hours / 24)} days`);

function ItemLink({ code }: { code: string }) {
  return (
    <Link href={`/staff/found-items/${code}`} className="font-mono underline">
      {code}
    </Link>
  );
}

export default async function SupervisorPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  const staff = await requireStaff();
  if (staff.role !== "supervisor") notFound();
  const { error } = await searchParams;
  const { data, response } = await (await serverApi()).GET("/supervisor/overview");
  if (!data) throw new Error(`Supervisor overview failed with ${response.status}`);
  // Masked emails can collide (asha@ and amit@ both show a***@), so tell those rows apart.
  const seen = data.assisted_by_account.map((row) => row.email);
  const sharedEmails = new Set(seen.filter((email, i) => seen.indexOf(email) !== i));

  return (
    <div className="py-6">
      <BackLink href="/staff">Staff home</BackLink>
      <h1 className="text-2xl font-semibold">Supervisor</h1>
      {error && (
        <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-red-900">
          {error}
        </p>
      )}

      <Section title="Counters" rows={data.counters}>
        {(row) => (
          <li key={row.counter_name} className="py-2">
            {row.counter_name} · {row.held} on the shelf · {row.drafts} drafts waiting for review
          </li>
        )}
      </Section>

      <Section title="Overdue transfers" rows={data.overdue_transfers}>
        {(row) => (
          <li key={row.reference_code} className="py-3">
            <ItemLink code={row.reference_code} /> {row.summary}
            <p className={muted}>
              {row.counter_name} to {row.destination_name}, sent {formatDay(row.sent_at)} · {row.open_claims} open claims
            </p>
          </li>
        )}
      </Section>

      <Section title="Missing from the shelf" rows={data.missing}>
        {(row) => (
          <li key={row.reference_code} className="py-3">
            <ItemLink code={row.reference_code} /> {row.summary}
            <p className={muted}>
              {row.counter_name} · missing since {formatDay(row.since)}
            </p>
          </li>
        )}
      </Section>

      <Section title="Online claims paused" rows={data.paused}>
        {(row) => (
          <li key={row.reference_code} className="py-3">
            <ItemLink code={row.reference_code} /> {row.summary}
            <p className={muted}>
              {row.counter_name} · paused since {formatDay(row.since)} · resume it from the item page
            </p>
          </li>
        )}
      </Section>

      <Section title="Flagged accounts" rows={data.flagged_accounts}>
        {(account) => (
          <li key={account.id} className="py-3">
            <div className="flex items-center justify-between gap-4">
              <span>{account.email}</span>
              <form action={clearFlagAction.bind(null, account.id)}>
                <ConfirmButton question={`Clear the flag on ${account.email}? Only claims closed after now will count towards a new one.`} className={button}>
                  Clear flag
                </ConfirmButton>
              </form>
            </div>
            <ul className={muted}>
              {account.claims.map((c) => (
                <li key={c.id}>
                  <Link href={`/staff/claims/${c.id}`} className="font-mono underline">
                    {c.claim_code}
                  </Link>{" "}
                  on {c.reference_code} · {c.status.replaceAll("_", " ")}
                  {c.assisted && " · walk-in"}
                </li>
              ))}
            </ul>
          </li>
        )}
      </Section>

      <section className="mt-8">
        <h2 className="text-lg font-semibold">Returned to owners, last 30 days</h2>
        <p>
          {data.returns.returned} returned
          {data.returns.median_hours !== null && <>, usually {wait(data.returns.median_hours)} after they were handed in (median)</>}
        </p>
      </section>

      <Section title="Decisions by recommendation, last 30 days" rows={data.decisions_by_recommendation}>
        {(row) => (
          <li key={row.recommendation ?? "none"} className="py-2">
            {row.recommendation ? (RECOMMENDATION[row.recommendation] ?? row.recommendation) : "No recommendation yet"} · {row.approved} approved ·{" "}
            {row.rejected} rejected
          </li>
        )}
      </Section>

      <Section title="Approvals against the recommendation, last 30 days" rows={data.approvals_against_recommendation}>
        {(row) => (
          <li key={row.claim_id} className="py-3">
            <span className="font-mono">{row.claim_code}</span> on <ItemLink code={row.reference_code} /> by {row.username}
            <p className={muted}>
              {RECOMMENDATION[row.recommendation] ?? row.recommendation} · {formatDay(row.decided_at)} · {row.decision_reason ? `“${row.decision_reason}”` : "reason removed"}
            </p>
          </li>
        )}
      </Section>

      <Section title="Items with two or more walk-in claims" rows={data.assisted_by_item}>
        {(row) => (
          <li key={row.reference_code} className="py-3">
            <ItemLink code={row.reference_code} /> {row.summary} · {row.claims} walk-in claims
          </li>
        )}
      </Section>

      <Section title="Walk-in claims per staff member" rows={data.assisted_by_staff}>
        {(row) => (
          <li key={row.username} className="py-2">
            {row.username} · {row.claims}
          </li>
        )}
      </Section>

      <Section title="Walk-in claims per recorded account" rows={data.assisted_by_account}>
        {(row) => (
          <li key={row.id} className="py-2">
            {row.email}
            {sharedEmails.has(row.email) && <span className={muted}> (account {row.id.slice(0, 4)})</span>} · {row.claims}
          </li>
        )}
      </Section>

      <Section title="Photo and hidden-detail views outside a claim, last 14 days" rows={data.views_outside_claims}>
        {(row) => (
          <li key={`${row.username}-${row.day}`} className="py-2">
            {formatDay(row.day)} · {row.username} · {row.views} views
          </li>
        )}
      </Section>

      <Section title="Walk-in reports per staff member, last 30 days" rows={data.reports_by_staff}>
        {(row) => (
          <li key={row.username} className="py-2">
            {row.username} · {row.reports}
          </li>
        )}
      </Section>

      <section className="mt-8">
        <h2 className="text-lg font-semibold">Match alerts, last 30 days</h2>
        <p>
          {data.alerts.sent} sent · {data.alerts.not_mine} answered &ldquo;This isn&apos;t mine&rdquo;
        </p>
      </section>

      <Section title="Emails that failed, last 30 days" rows={data.failed_emails}>
        {(row) => (
          <li key={row.id} className="py-3">
            {row.email} · {MESSAGE[row.message] ?? row.message}
            <p className={muted}>
              <span className="font-mono">{row.code}</span>
              {row.reference_code && <> on {row.reference_code}</>} · {formatDay(row.created_at)} · {row.error}
            </p>
          </li>
        )}
      </Section>

      <Section title="Turning unclaimed within 7 days" rows={data.near_unclaimed}>
        {(row) => (
          <li key={row.reference_code} className="py-3">
            <ItemLink code={row.reference_code} /> {row.summary}
            <p className={muted}>
              {row.counter_name} · unclaimed from {formatDay(row.since)}
            </p>
          </li>
        )}
      </Section>

      <Section title="Unclaimed items" rows={data.unclaimed}>
        {(row) => (
          <li key={row.reference_code} className="py-3">
            <ItemLink code={row.reference_code} /> {row.summary}
            <p className={muted}>
              {row.counter_name} · handed in {formatDay(row.since)}
            </p>
          </li>
        )}
      </Section>

      <Section title="Staff accounts" rows={data.staff}>
        {(member) => (
          <li key={member.id} className="flex items-center justify-between gap-4 py-2">
            <span>
              {member.username} · {member.counter_name ?? "Supervisor"}
              {!member.is_active && <span className={muted}> · deactivated</span>}
            </span>
            {member.is_active && member.username !== staff.username && (
              <form action={deactivateAction.bind(null, member.id)}>
                <ConfirmButton question={`Deactivate ${member.username}? They're signed out at once and there's no way to turn the account back on here.`} className={button}>
                  Deactivate
                </ConfirmButton>
              </form>
            )}
          </li>
        )}
      </Section>
    </div>
  );
}
