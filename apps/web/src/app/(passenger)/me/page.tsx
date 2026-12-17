import Link from "next/link";
import { ConfirmButton } from "@/components/confirm-button";
import { serverApi } from "@/lib/api";
import { formatTime } from "@/lib/format";
import { getStrings } from "@/lib/language";
import { getPassenger } from "@/lib/passenger-session";
import { openAlertAction, renewReportAction, withdrawReportAction } from "./actions";

export default async function MePage({ searchParams }: { searchParams: Promise<{ not_mine?: string }> }) {
  const t = await getStrings();
  const day = new Intl.DateTimeFormat(t.locale, { day: "numeric", month: "long", timeZone: "Asia/Kolkata" });
  const reportStatus: Record<string, string> = t.reportStatus;
  const claimStatus: Record<string, string> = t.claimStatus;
  const { not_mine } = await searchParams;
  const passenger = await getPassenger();
  if (!passenger) {
    return (
      <article className="py-8">
        <h1 className="text-2xl font-semibold">{t.yourItems}</h1>
        <p className="mt-2">
          {t.signInLater}{" "}
          <Link href="/" className="underline">
            {t.searchForIt}
          </Link>
        </p>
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
    <article className="py-8">
      <h1 className="text-2xl font-semibold">{t.yourItems}</h1>
      <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">{t.signedInAs(passenger.email)}</p>

      {not_mine && (
        <p role="status" className="mt-4">
          {t.thanksNotMine}
        </p>
      )}

      {alerts.length > 0 && (
        <>
          <h2 className="mt-8 text-lg font-semibold">{t.alerts}</h2>
          <ul className="divide-y divide-neutral-200 dark:divide-neutral-800">
            {alerts.map((a) => (
              <li key={a.id} className="py-3">
                <form action={openAlertAction.bind(null, a.id, a.link)}>
                  <button className="w-full text-left">
                    <span className="flex items-baseline justify-between gap-4">
                      <span className={a.is_read ? "underline" : "font-semibold underline"}>{a.title}</span>
                      {!a.is_read && <span className="shrink-0 text-sm font-medium">{t.newAlert}</span>}
                    </span>
                    <span className="block break-words">{a.body}</span>
                    <span className="text-sm text-neutral-600 dark:text-neutral-400">{day.format(new Date(a.created_at))}</span>
                  </button>
                </form>
              </li>
            ))}
          </ul>
        </>
      )}

      <h2 className="mt-8 text-lg font-semibold">{t.yourReports}</h2>
      {reports.length === 0 && (
        <p className="mt-2">
          {t.noReports}{" "}
          <Link href="/report" className="underline">
            {t.reportTitle}
          </Link>
        </p>
      )}
      <ul className="divide-y divide-neutral-200 dark:divide-neutral-800">
        {reports.map((r) => (
          <li key={r.id} className="py-3">
            <div className="flex items-baseline justify-between gap-4">
              <span className="min-w-0 break-words">{r.text}</span>
              <span className="shrink-0 text-sm font-medium">{reportStatus[r.status] ?? r.status}</span>
            </div>
            <p className="text-sm text-neutral-600 dark:text-neutral-400">
              <span className="font-mono">{r.report_code}</span> · {r.operator_name} · {t.sentOn(day.format(new Date(r.filed_at)))}
              {r.status === "open" && r.expires_at && <> · {t.openUntil(day.format(new Date(r.expires_at)))}</>}
            </p>
            {r.checks && (
              <p className="mt-1 text-sm">
                {t.checks(r.checks.items, r.checks.counters, day.format(new Date(r.checks.since)))}{" "}
                {r.checks.last_checked_at ? t.lastCheck(formatTime(r.checks.last_checked_at, t.locale)) : t.firstCheck}
              </p>
            )}
            {r.can_renew && (
              <form action={renewReportAction.bind(null, r.id)} className="mt-2">
                <button className="rounded-lg border border-neutral-500 px-4 py-2 font-medium">{t.keepLooking}</button>
              </form>
            )}
            {r.next_steps.length > 0 && (
              <details className="mt-1 text-sm">
                <summary className="cursor-pointer underline">{t.otherThings}</summary>
                <ul className="mt-1 list-disc pl-5">
                  {r.next_steps.map((step) => (
                    <li key={step}>{step}</li>
                  ))}
                </ul>
              </details>
            )}
            {(r.status === "open" || r.status === "processing") && (
              <form action={withdrawReportAction.bind(null, r.id)} className="mt-1">
                <ConfirmButton question={t.withdrawQuestion(r.report_code)} className="text-sm underline">
                  {t.withdraw}
                </ConfirmButton>
              </form>
            )}
          </li>
        ))}
      </ul>

      <h2 className="mt-8 text-lg font-semibold">{t.yourClaims}</h2>
      {claims.length === 0 ? (
        <p className="mt-4">
          {t.noClaims}{" "}
          <Link href="/" className="underline">
            {t.searchForIt}
          </Link>
        </p>
      ) : (
        <ul className="mt-4 divide-y divide-neutral-200 dark:divide-neutral-800">
          {claims.map((c) => (
            <li key={c.id}>
              <Link href={`/claims/${c.id}`} className="flex items-baseline justify-between gap-4 py-3">
                <span>
                  <span className="block">{c.item.summary}</span>
                  <span className="font-mono text-sm">{c.claim_code}</span>
                  <span className="text-sm text-neutral-600 dark:text-neutral-400">
                    {" "}
                    · {t.startedOn(day.format(new Date(c.started_at)))}
                  </span>
                </span>
                <span className="shrink-0 text-sm font-medium">{claimStatus[c.status] ?? c.status}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}
