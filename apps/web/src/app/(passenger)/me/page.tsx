import { Banner } from "@/components/banner";
import { UserRound } from "lucide-react";
import Link from "next/link";
import { ConfirmButton } from "@/components/confirm-button";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { serverApi } from "@/lib/api";
import { cn } from "@/lib/utils";
import { getPassenger } from "@/lib/passenger-session";
import { deleteAccountAction, openAlertAction, renewReportAction, withdrawReportAction } from "./actions";

const STATUS: Record<string, string> = {
  awaiting_answers: "Answer the questions",
  judging_answers: "Checking your answers",
  awaiting_staff_decision: "Go to the counter",
  approved: "Returned to you",
  rejected: "Not approved",
  withdrawn: "Withdrawn",
  expired_unanswered: "Closed, questions not answered",
  expired_no_show: "Closed, not collected in time",
  closed_item_unavailable: "Closed, no longer available",
};

const REPORT_STATUS: Record<string, string> = {
  processing: "Being read",
  open: "Open",
  resolved: "Found",
  withdrawn: "Withdrawn",
  expired: "Expired",
};

const timeFormat = new Intl.DateTimeFormat("en-IN", {
  day: "numeric",
  month: "long",
  hour: "numeric",
  minute: "2-digit",
  timeZone: "Asia/Kolkata",
});
// One alert, report or claim: the same white card as a search result.
const row = "block rounded-xl bg-card p-4 ring-1 ring-foreground/10";
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const dateFormat = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "long", timeZone: "Asia/Kolkata" });

export default async function MePage({ searchParams }: { searchParams: Promise<{ not_mine?: string; delete?: string; deleted?: string }> }) {
  const { not_mine, delete: refused, deleted } = await searchParams;
  const passenger = await getPassenger();
  if (!passenger) {
    return (
      <article>
        <Banner>
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Your items</h1>
        </Banner>
        {deleted && (
          <p role="status" className="mt-6">
            Your account is deleted.
          </p>
        )}
        <Card className="mt-6">
          <CardContent className="flex flex-col items-center py-8 text-center">
            <span className="grid size-14 place-items-center rounded-2xl bg-accent text-accent-foreground">
              <UserRound className="size-7" />
            </span>
            <p className="mt-4 text-lg font-medium">Nothing here yet</p>
            <p className="mt-1 max-w-md text-muted-foreground">
              You&apos;ll sign in with your email when you claim an item or report one lost. Your claims and reports then show up here.
            </p>
            <div className="mt-5 flex flex-wrap justify-center gap-2">
              <Link href="/search" className={buttonVariants({ size: "lg" })}>
                Search for what you lost
              </Link>
              <Link href="/report" className={buttonVariants({ variant: "outline", size: "lg" })}>
                Report it lost
              </Link>
            </div>
          </CardContent>
        </Card>
      </article>
    );
  }
  const api = await serverApi();
  const [{ data: alerts }, { data: claims }, { data: reports }] = await Promise.all([
    api.GET("/notifications"),
    api.GET("/claims/mine"),
    api.GET("/lost-reports/mine"),
  ]);
  if (!alerts || !claims || !reports) throw new Error("Couldn't load your alerts, claims and reports");

  return (
    <article>
      <Banner>
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Your items</h1>
        <p className="mt-2 break-words text-sky-ink">Signed in as {passenger.email}</p>
      </Banner>

      {not_mine && (
        <p role="status" className="mt-4">
          Thanks for telling us. We won&apos;t match that item with your report again, and we&apos;re still checking new ones.
        </p>
      )}

      {alerts.length > 0 && (
        <>
          <h2 className="mt-8 text-lg font-semibold">Alerts</h2>
          <ul className="mt-3 space-y-3">
            {alerts.map((a) => (
              <li key={a.id} className={cn(row, !a.is_read && "ring-primary/40")}>
                <form action={openAlertAction.bind(null, a.id, a.link)}>
                  <button className="w-full text-left">
                    <span className="flex items-baseline justify-between gap-4">
                      <span className={a.is_read ? "underline" : "font-semibold underline"}>{a.title}</span>
                      {!a.is_read && <Badge className="shrink-0">New</Badge>}
                    </span>
                    <span className="block break-words">{a.body}</span>
                    <span className="text-sm text-muted-foreground">{dateFormat.format(new Date(a.created_at))}</span>
                  </button>
                </form>
              </li>
            ))}
          </ul>
        </>
      )}

      <h2 className="mt-8 text-lg font-semibold">Your reports</h2>
      {reports.length === 0 && (
        <p className="mt-2">
          No reports yet.{" "}
          <Link href="/report" className="underline">
            Tell us what you lost
          </Link>
          .
        </p>
      )}
      <ul className="mt-3 space-y-3">
        {reports.map((r) => (
          <li key={r.id} className={row}>
            <div className="flex items-baseline justify-between gap-4">
              <span className="min-w-0 break-words">{r.text ?? "Description deleted to protect your privacy"}</span>
              <Badge variant="secondary" className="shrink-0">{REPORT_STATUS[r.status] ?? r.status}</Badge>
            </div>
            <p className="text-sm text-muted-foreground">
              <span className="font-mono">{r.report_code}</span> · {r.operator_name} · sent {dateFormat.format(new Date(r.filed_at))}
              {r.status === "open" && r.expires_at && <> · open until {dateFormat.format(new Date(r.expires_at))}</>}
            </p>
            {r.checks && (
              <p className="mt-1 text-sm">
                {plural(r.checks.items, "item")} handed in at {plural(r.checks.counters, "counter")} since{" "}
                {dateFormat.format(new Date(r.checks.since))}. Every new item is checked against your report.{" "}
                {r.checks.last_checked_at
                  ? `Last check ${timeFormat.format(new Date(r.checks.last_checked_at))}.`
                  : "The first check is still running."}
              </p>
            )}
            {r.can_renew && (
              <form action={renewReportAction.bind(null, r.id)} className="mt-2">
                <button className="rounded-lg border border-input bg-card px-4 py-2 font-medium">Keep looking</button>
              </form>
            )}
            {r.next_steps.length > 0 && (
              <details className="mt-1 text-sm">
                <summary className="cursor-pointer underline">Other things you can do</summary>
                <ul className="mt-1 list-disc pl-5">
                  {r.next_steps.map((step) => (
                    <li key={step}>{step}</li>
                  ))}
                </ul>
              </details>
            )}
            {(r.status === "open" || r.status === "processing") && (
              <form action={withdrawReportAction.bind(null, r.id)} className="mt-1">
                <ConfirmButton danger question={`Withdraw report ${r.report_code}? We'll stop checking new items against it.`} className="text-sm underline">
                  Withdraw
                </ConfirmButton>
              </form>
            )}
          </li>
        ))}
      </ul>

      <h2 className="mt-8 text-lg font-semibold">Your claims</h2>
      {claims.length === 0 ? (
        <p className="mt-4">
          No claims yet.{" "}
          <Link href="/search" className="underline">
            Search for what you lost
          </Link>
          .
        </p>
      ) : (
        <ul className="mt-3 space-y-3">
          {claims.map((c) => (
            <li key={c.id}>
              <Link href={`/claims/${c.id}`} className={cn(row, "flex items-start justify-between gap-4 transition-shadow hover:shadow-md")}>
                <span>
                  <span className="block">{c.item.summary}</span>
                  <span className="font-mono text-sm">{c.claim_code}</span>
                  <span className="text-sm text-muted-foreground">
                    {" "}
                    · started {dateFormat.format(new Date(c.started_at))}
                  </span>
                </span>
                <Badge variant="secondary" className="shrink-0">{STATUS[c.status] ?? c.status}</Badge>
              </Link>
            </li>
          ))}
        </ul>
      )}

      <h2 className="mt-12 text-lg font-semibold">Delete your account</h2>
      <p className="mt-2 text-sm">
        We&apos;ll withdraw your open reports and erase their descriptions, your alerts and your chats with the assistant. Counter staff keep
        their record of your claims until its usual deletion date. You can sign in again with the same email later, as a new account.
      </p>
      {refused && (
        <p role="alert" className="mt-2 rounded-lg bg-red-50 p-3 text-red-800">
          One of your claims is still open. Withdraw it, or wait until it closes.
        </p>
      )}
      <form action={deleteAccountAction} className="mt-3">
        <ConfirmButton danger question="Delete your account? This can't be undone." className="rounded-lg border border-red-700 px-4 py-2 font-medium text-red-800">
          Delete my account
        </ConfirmButton>
      </form>
    </article>
  );
}
