import { serverApi } from "@/lib/api";
import { todayInIndia } from "@/lib/format";
import { getPassenger } from "@/lib/passenger-session";
import { ReportForm } from "./report-form";

export default async function ReportPage() {
  const [passenger, { data: counters, response }] = await Promise.all([
    getPassenger(),
    (await serverApi()).GET("/service-counters"),
  ]);
  if (!counters) throw new Error(`Counters lookup failed with ${response.status}`);
  const networks = [...new Map(counters.map((c) => [c.operator_id, c.operator_name]))];

  return (
    <article className="py-8">
      <h1 className="text-2xl font-semibold">Tell us what you lost</h1>
      <p className="mt-2">We&apos;ll check every item handed in against your report.</p>
      <ReportForm networks={networks} today={todayInIndia()} signedIn={passenger !== null} />
    </article>
  );
}
