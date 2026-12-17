import Link from "next/link";
import { notFound } from "next/navigation";
import { AutoRefresh } from "@/components/auto-refresh";
import { ConfirmButton } from "@/components/confirm-button";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { requireStaff } from "@/lib/staff-session";
import { attachEmailAction, reportCodeAction, staffRenewAction, staffWithdrawAction } from "../actions";

const STATUS: Record<string, string> = {
  processing: "Being read",
  open: "Open",
  resolved: "Found and handed over",
  withdrawn: "Withdrawn",
  expired: "Closed, nothing found in time",
};
const box = "mt-6 rounded-lg border border-neutral-300 p-4 dark:border-neutral-700";
const small = "rounded-lg border border-neutral-500 px-4 py-2 font-medium";
const field = "min-w-0 flex-1 rounded-lg border border-neutral-500 px-3 py-2";

export default async function StaffReportPage({
  params,
  searchParams,
}: {
  params: Promise<{ code: string }>;
  searchParams: Promise<{ error?: string; code_sent?: string }>;
}) {
  await requireStaff();
  const [{ code }, { error, code_sent: codeSent }] = await Promise.all([params, searchParams]);
  const { data: report, response } = await (await serverApi()).GET("/lost-reports/lookup", { params: { query: { code } } });
  if (response.status === 404 || response.status === 422) notFound();
  if (!report) throw new Error(`Report lookup failed with ${response.status}`);
  const active = report.status === "open" || report.status === "processing";
  const ref = { id: report.id, code: report.report_code };

  return (
    <div className="py-6">
      {report.status === "processing" && <AutoRefresh seconds={10} />}
      <Link href="/staff" className="text-sm underline">
        ‹ Staff home
      </Link>
      <p className="mt-2 text-sm">Lost report</p>
      <h1 className="font-mono text-3xl font-semibold">{report.report_code}</h1>
      <p className="mt-1 font-medium">{STATUS[report.status] ?? report.status}</p>
      {error && (
        <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-red-800 dark:bg-red-950 dark:text-red-300">
          {error}
        </p>
      )}
      <p className="mt-4 break-words">{report.text ?? "The description was deleted some time after this report closed."}</p>
      <p className="text-sm text-neutral-600 dark:text-neutral-400">
        {report.lost_on && <>Lost {formatDay(report.lost_on)}</>}
        {report.lost_location && <> · {report.lost_location}</>} · sent {formatDay(report.filed_at)}
        {active && <> · open until {formatDay(report.closes_at)}</>}
      </p>
      <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">
        {report.filed_by_staff ? "Filed by staff for a walk-in" : "Sent by the passenger, who manages it on their own page"}
        {report.email && <> · alerts go to {report.email}</>}
      </p>
      {report.filed_by_staff && active && (
        <Link href={`/staff/reports/${report.report_code}/slip`} className="mt-3 inline-block underline">
          Print their slip
        </Link>
      )}

      {active && (
        <section className={box}>
          <h2 className="text-lg font-semibold">Possible matches ({report.matches.length})</h2>
          {report.matches.length === 0 && <p className="mt-1">Nothing yet. Every new item is checked against this report.</p>}
          <ul className="divide-y divide-neutral-300 dark:divide-neutral-700">
            {report.matches.map((m) => (
              <li key={m.reference_code} className="py-3">
                {m.summary}
                <p className="text-sm text-neutral-600 dark:text-neutral-400">
                  {m.at_my_counter ? (
                    <Link href={`/staff/found-items/${m.reference_code}`} className="font-mono underline">
                      {m.reference_code}
                    </Link>
                  ) : (
                    <span className="font-mono">{m.reference_code}</span>
                  )}{" "}
                  · {m.in_transit ? `on its way to ${m.counter_name}` : `at ${m.counter_name}`} · {m.open_status}
                </p>
                {(m.staff_locating || m.delayed) && (
                  <p className="text-sm font-medium">
                    {m.staff_locating ? "Staff are locating it. Don't send the person there yet." : "Delayed on the way. Don't send the person there yet."}
                  </p>
                )}
              </li>
            ))}
          </ul>
          {report.matches.length > 0 && (
            <p className="text-sm">To collect one, the person makes a claim at that counter with photo ID and proof. This code isn&apos;t proof.</p>
          )}
        </section>
      )}

      {report.filed_by_staff && active && !report.email && (
        <section className={box}>
          <h2 className="text-lg font-semibold">Add their email (optional)</h2>
          <p className="mt-1 text-sm">Send a code and type the code they read out. Alerts about this report then go to that email.</p>
          {codeSent ? (
            <>
              <form action={attachEmailAction.bind(null, ref)} className="mt-2 flex gap-2">
                <input type="hidden" name="email" value={codeSent} />
                <input name="code" required inputMode="numeric" placeholder="6-digit code" aria-label={`Code sent to ${codeSent}`} className={`${field} font-mono`} />
                <button className={small}>Check</button>
              </form>
              <Link href={`/staff/reports/${report.report_code}`} className="mt-2 inline-block text-sm underline">
                Send a new code or change the email
              </Link>
            </>
          ) : (
            <form action={reportCodeAction.bind(null, ref)} className="mt-2 flex gap-2">
              <input name="email" type="email" required placeholder="their@email.com" aria-label="Their email" className={field} />
              <button className={small}>Send code</button>
            </form>
          )}
        </section>
      )}

      {report.filed_by_staff && active && (
        <div className="mt-6 flex flex-wrap gap-3">
          {report.can_renew && (
            <form action={staffRenewAction.bind(null, ref)}>
              <ConfirmButton question={`Keep looking for ${report.report_code}? A report can be extended once.`} className={small}>
                Keep looking longer
              </ConfirmButton>
            </form>
          )}
          <form action={staffWithdrawAction.bind(null, ref)}>
            <ConfirmButton question={`Withdraw ${report.report_code}? We'll stop checking new items against it.`} className={small}>
              Withdraw
            </ConfirmButton>
          </form>
        </div>
      )}
    </div>
  );
}
