import Link from "next/link";
import { requireStaff } from "@/lib/staff-session";
import { signOutAction } from "../actions";

export default async function StaffLayout({ children }: { children: React.ReactNode }) {
  const staff = await requireStaff();

  return (
    <div className="mx-auto min-h-dvh max-w-2xl px-4">
      {/* Phones get two rows: the title and Sign out, then the links and who's signed in. */}
      <header className="flex flex-wrap items-center gap-x-4 gap-y-2 py-4 print:hidden">
        <Link href="/staff" className="whitespace-nowrap text-lg font-semibold">
          Lost and found · Staff
        </Link>
        <form action={signOutAction} className="ml-auto text-sm sm:order-last sm:ml-0">
          <button type="submit" className="rounded-lg border border-input bg-card px-3 py-1">
            Sign out
          </button>
        </form>
        <div className="flex w-full items-center gap-3 text-sm sm:w-auto sm:flex-1 sm:basis-0 sm:justify-end">
          <Link href="/staff/found-items" className="underline">
            Items
          </Link>
          {staff.role === "supervisor" && (
            <Link href="/staff/supervisor" className="underline">
              Supervisor
            </Link>
          )}
          <span className="ml-auto min-w-0 text-right wrap-anywhere text-muted-foreground sm:ml-0">
            {staff.username} · {staff.counter_name ?? "All networks"}
          </span>
        </div>
      </header>
      <main>{children}</main>
    </div>
  );
}
