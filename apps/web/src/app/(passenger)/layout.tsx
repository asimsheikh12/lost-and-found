import { LogIn, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { PassengerNav } from "@/components/passenger-nav";
import { buttonVariants } from "@/components/ui/button";

export default function PassengerLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="sticky top-0 z-20 border-b bg-background/80 backdrop-blur-lg">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between px-4">
          <Link href="/" className="flex items-center gap-2.5 font-semibold tracking-tight">
            <span aria-hidden className="grid size-9 place-items-center rounded-xl bg-butter text-xs font-bold text-foreground">
              L&amp;F
            </span>
            <span className="text-lg">Lost and found</span>
          </Link>
          <div className="flex items-center gap-3">
            <PassengerNav />
            {/* /staff opens the dashboard when signed in, the sign-in page otherwise. */}
            <Link href="/staff" className={buttonVariants({ variant: "outline", size: "sm" })}>
              <LogIn aria-hidden />
              {/* Tablets show the tabs too, so the label is short there. */}
              <span className="sm:hidden lg:inline">Staff sign in</span>
              <span className="hidden sm:inline lg:hidden">Staff</span>
            </Link>
          </div>
        </div>
      </header>
      {/* Bottom padding on phones keeps the last line clear of the tab bar. */}
      {/* data-wide: the home page, which has the chat beside its text. Forms and lists read better narrower. */}
      <main className="mx-auto w-full max-w-5xl flex-1 has-data-wide:max-w-7xl px-4 pt-6 pb-28 sm:pt-10 sm:pb-12">{children}</main>
      <PassengerNav tabs />
      <footer className="border-t">
        <div className="mx-auto mb-20 flex max-w-7xl items-center gap-2 px-4 py-6 text-sm text-muted-foreground sm:mb-0">
          <ShieldCheck className="size-5 shrink-0 text-leaf" />
          This service is free. Staff will never ask you to pay.
        </div>
      </footer>
    </div>
  );
}
