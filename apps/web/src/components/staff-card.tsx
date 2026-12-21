import Link from "next/link";

/** The centred card of the staff pages that have no header: signing in, and choosing a password. */
export function StaffCard({ title, intro, children }: { title: string; intro?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="overflow-clip rounded-3xl border bg-card shadow-lg shadow-foreground/5">
      <div className="bg-sky p-6 sm:px-8">
        <Link href="/" className="flex w-fit items-center gap-2.5 font-semibold tracking-tight">
          <span aria-hidden className="grid size-9 place-items-center rounded-xl bg-butter text-xs font-bold">
            L&amp;F
          </span>
          Lost and found
        </Link>
        <h1 className="mt-6 text-2xl font-semibold tracking-tight">{title}</h1>
        {intro && <p className="mt-1 text-sm wrap-anywhere text-sky-ink">{intro}</p>}
      </div>
      <div className="p-6 sm:p-8">{children}</div>
    </div>
  );
}

/** Puts the card, and the links around it, in the middle of the screen. */
export function StaffCardPage({ children }: { children: React.ReactNode }) {
  return (
    <main className="grid min-h-dvh items-center px-4 py-8">
      <div className="mx-auto w-full max-w-md">{children}</div>
    </main>
  );
}
