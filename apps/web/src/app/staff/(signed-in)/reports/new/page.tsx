import { Banner } from "@/components/banner";
import { serverApi } from "@/lib/api";
import { todayInIndia } from "@/lib/format";
import { requireStaff } from "@/lib/staff-session";
import { WalkInForm } from "./walk-in-form";
import { BackLink } from "@/components/back-link";

export default async function WalkInReportPage() {
  const staff = await requireStaff();
  // Counter staff file on their own network. A supervisor covers them all, so they choose.
  const { data: counters = [] } = staff.operator_name ? {} : await (await serverApi()).GET("/service-counters");
  const networks = [...new Map(counters.map((c) => [c.operator_id, c.operator_name]))];
  return (
    <div className="py-6">
      <BackLink href="/staff">Staff home</BackLink>
      <Banner>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Report for a walk-in</h1>
        <p className="mt-2">
          For someone without a phone or email who lost something{staff.operator_name && ` on ${staff.operator_name}`}. Type what they say. They get a slip with a code to check back
          with.
        </p>
      </Banner>
      <WalkInForm today={todayInIndia()} networks={networks} />
    </div>
  );
}
