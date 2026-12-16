import Link from "next/link";
import { getStaffHome } from "@/lib/fake-data";

// shortcut: no staff sign-in yet and only fake data behind it, add the session check before any real data reaches these pages
export default function StaffLayout({ children }: { children: React.ReactNode }) {
  const { counter_name } = getStaffHome();

  return (
    <div className="mx-auto min-h-dvh max-w-2xl px-4">
      <header className="flex items-baseline justify-between py-4">
        <Link href="/staff" className="text-lg font-semibold">
          Lost and found · Staff
        </Link>
        <span className="text-sm text-neutral-600 dark:text-neutral-400">{counter_name} counter</span>
      </header>
      <main>{children}</main>
    </div>
  );
}
