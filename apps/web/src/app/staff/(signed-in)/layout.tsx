import Link from "next/link";
import { requireStaff } from "@/lib/staff-session";
import { signOutAction } from "../actions";

export default async function StaffLayout({ children }: { children: React.ReactNode }) {
  const staff = await requireStaff();

  return (
    <div className="min-h-dvh">
      {/* Phones get two rows: the title and Sign out, then the links and who's signed in. */}
      <header className="border-b bg-background/80 print:hidden">
        <div className="mx-auto flex max-w-2xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
          <Link href="/staff" className="flex items-center gap-2.5 whitespace-nowrap font-semibold tracking-tight">
            <span aria-hidden className="grid size-9 place-items-center rounded-xl bg-butter text-xs font-bold max-[359px]:hidden">
              L&amp;F
            </span>
            Lost and found · Staff
          </Link>
          <form action={signOutAction} className="ml-auto text-sm sm:order-last sm:ml-0">
            <button type="submit" className="rounded-full border border-input bg-card px-3 py-1">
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
        </div>
      </header>
      <main className="mx-auto max-w-2xl px-4 pb-8">{children}</main>
    </div>
  );
}
