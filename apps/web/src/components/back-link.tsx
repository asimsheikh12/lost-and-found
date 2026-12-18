import { ArrowLeft } from "lucide-react";
import Link from "next/link";

/** A link to the page this one sits under, not the browser's last page, so it also works when
 * the page was opened from an email or a shared link. Left off printed slips. */
export function BackLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      className="mb-3 flex w-fit items-center gap-1.5 py-1 text-sm font-medium text-muted-foreground hover:text-foreground print:hidden"
    >
      <ArrowLeft aria-hidden className="size-4" />
      {children}
    </Link>
  );
}
