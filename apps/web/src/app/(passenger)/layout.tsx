import Link from "next/link";

export default function PassengerLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="mx-auto flex min-h-dvh max-w-2xl flex-col px-4">
      <header className="flex items-baseline justify-between py-4">
        <Link href="/" className="text-lg font-semibold">
          Lost and found
        </Link>
        <Link href="/me" className="underline">
          Your claims
        </Link>
      </header>
      <main className="flex-1">{children}</main>
      <footer className="py-6 text-sm text-neutral-600 dark:text-neutral-400">
        This service is free. Staff will never ask you to pay.
      </footer>
    </div>
  );
}
