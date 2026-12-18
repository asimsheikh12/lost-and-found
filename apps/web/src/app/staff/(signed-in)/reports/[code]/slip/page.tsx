import { notFound } from "next/navigation";
import { PrintButton } from "@/components/print-button";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { requireStaff } from "@/lib/staff-session";
import { BackLink } from "@/components/back-link";

const CHECK_BACK_DAYS = 7;

/** What a walk-in takes away: the code to check back with, where to call, and when it closes. */
export default async function ReportSlipPage({ params }: { params: Promise<{ code: string }> }) {
  await requireStaff();
  const { code } = await params;
  const { data: report, response } = await (await serverApi()).GET("/lost-reports/lookup", { params: { query: { code } } });
  if (response.status === 404 || response.status === 422 || (report && !report.filed_by_staff)) notFound();
  if (!report) throw new Error(`Report lookup failed with ${response.status}`);
  // From today, so a slip printed again later doesn't show a past date.
  const checkBack = new Date();
  checkBack.setDate(checkBack.getDate() + CHECK_BACK_DAYS);

  return (
    <article className="py-6">
      <BackLink href={`/staff/reports/${code}`}>Report</BackLink>
      <PrintButton />
      <h1 className="mt-4 text-xl font-semibold">Lost item report</h1>
      <p className="mt-4 text-sm">Your report code</p>
      <p className="font-mono text-4xl font-semibold tracking-wider">{report.report_code}</p>
      {report.text && <p className="mt-4 break-words">You told us: {report.text}</p>}
      <p className="mt-4 font-semibold">Check back from {formatDay(checkBack.toISOString())}.</p>
      <p className="mt-1">
        Show this code at any of our lost and found counters, or call {report.counter_phone ? `${report.counter_name}: ${report.counter_phone}` : report.help_contact}
        .
      </p>
      <p className="mt-1">We check every new item against your report until {formatDay(report.closes_at)}.</p>
      <p className="mt-4 text-sm">To collect an item, bring your photo ID and proof that it&apos;s yours. This code isn&apos;t proof. This service is free.</p>
    </article>
  );
}
