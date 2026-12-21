import Link from "next/link";

export function ReportSent({ code }: { code: string }) {
  return (
    <section role="status" className="rounded-2xl border bg-card p-4 sm:p-6">
      <h2 className="text-xl font-semibold">Report sent</h2>
      <p className="mt-4 text-sm text-muted-foreground">Your report code</p>
      <p className="font-mono text-3xl font-semibold tracking-wider sm:text-4xl">{code}</p>
      <p className="mt-4">
        We&apos;re watching for it. You can follow your report on{" "}
        <Link href="/me" className="underline">
          your page
        </Link>
        .
      </p>
    </section>
  );
}
