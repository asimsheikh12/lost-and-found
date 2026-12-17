import Link from "next/link";
import { requireStaff } from "@/lib/staff-session";
import { signOutAction } from "../actions";

export default async function StaffLayout({ children }: { children: React.ReactNode }) {
  const staff = await requireStaff();

  return (
    <div className="mx-auto min-h-dvh max-w-2xl px-4">
      <header className="flex items-center justify-between gap-4 py-4">
        <Link href="/staff" className="text-lg font-semibold">
          Lost and found · Staff
        </Link>
        <div className="flex items-center gap-3 text-sm">
          <Link href="/staff/found-items" className="underline">
            Items
          </Link>
          {staff.role === "supervisor" && (
            <Link href="/staff/supervisor" className="underline">
              Supervisor
            </Link>
          )}
          <span className="text-neutral-600 dark:text-neutral-400">
            {staff.username} · {staff.counter_name ?? staff.operator_name}
          </span>
          <form action={signOutAction}>
            <button type="submit" className="rounded-lg border border-neutral-500 px-3 py-1">
              Sign out
            </button>
          </form>
        </div>
      </header>
      <main>{children}</main>
    </div>
  );
}
