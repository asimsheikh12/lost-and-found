import { todayInIndia } from "@/lib/format";
import { requireStaff } from "@/lib/staff-session";
import { WalkInForm } from "./walk-in-form";
import { BackLink } from "@/components/back-link";

export default async function WalkInReportPage() {
  const staff = await requireStaff();
  return (
    <div className="py-6">
      <BackLink href="/staff">Staff home</BackLink>
      <h1 className="text-2xl font-semibold">Report for a walk-in</h1>
      <p className="mt-2">
        For someone without a phone or email who lost something on {staff.operator_name}. Type what they say. They get a slip with a code to check back
        with.
      </p>
      <WalkInForm today={todayInIndia()} />
    </div>
  );
}
