import { serverApi } from "@/lib/api";
import { todayInIndia } from "@/lib/format";
import { getStrings } from "@/lib/language";
import { getPassenger } from "@/lib/passenger-session";
import { ReportForm } from "./report-form";

export default async function ReportPage() {
  const t = await getStrings();
  const [passenger, { data: counters, response }] = await Promise.all([
    getPassenger(),
    (await serverApi()).GET("/service-counters"),
  ]);
  if (!counters) throw new Error(`Counters lookup failed with ${response.status}`);
  const networks = [...new Map(counters.map((c) => [c.operator_id, c.operator_name]))];

  return (
    <article className="py-8">
      <h1 className="text-2xl font-semibold">{t.reportTitle}</h1>
      <p className="mt-2">{t.reportIntro}</p>
      <ReportForm networks={networks} today={todayInIndia()} signedIn={passenger !== null} />
    </article>
  );
}
