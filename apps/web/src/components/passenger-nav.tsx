"use client";

import { CircleHelp, MessageCircle, Search, UserRound } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

const LINKS = [
  { href: "/", label: "Home", Icon: MessageCircle },
  { href: "/search", label: "Search", Icon: Search },
  { href: "/me", label: "Your items", Icon: UserRound },
  { href: "/help", label: "Help", Icon: CircleHelp },
];

// The report form and item and claim pages belong under Home, Search and Your items, so those tabs stay lit there.
function isCurrent(path: string, href: string): boolean {
  if (href === "/") return path === "/" || path.startsWith("/report");
  if (href === "/search") return path.startsWith("/search") || path.startsWith("/items");
  if (href === "/me") return path.startsWith("/me") || path.startsWith("/claims");
  return path.startsWith(href);
}

/** The top links on wider screens, or with `tabs` the tab bar along the bottom on phones. The tab
 * bar goes outside the header: the header's blur would pin it to the header instead of the screen. */
export function PassengerNav({ tabs = false }: { tabs?: boolean }) {
  const path = usePathname();
  if (tabs) {
    return (
      <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-20 grid grid-cols-4 border-t bg-background/90 pb-[env(safe-area-inset-bottom)] backdrop-blur-lg sm:hidden">
        {LINKS.map(({ href, label, Icon }) => {
          const current = isCurrent(path, href);
          return (
            <Link
              key={href}
              href={href}
              aria-current={current ? "page" : undefined}
              className={cn("flex flex-col items-center gap-1 py-2.5 text-[11px] font-medium text-muted-foreground", current && "text-primary")}
            >
              <span className={cn("grid h-7 w-12 place-items-center rounded-full transition-colors", current && "bg-accent")}>
                <Icon className="size-5" />
              </span>
              {label}
            </Link>
          );
        })}
      </nav>
    );
  }
  return (
    <nav aria-label="Main" className="hidden items-center gap-1 rounded-full bg-muted p-1 sm:flex">
      {LINKS.map(({ href, label }) => (
        <Link
          key={href}
          href={href}
          aria-current={isCurrent(path, href) ? "page" : undefined}
          className="rounded-full px-4 py-1.5 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground aria-[current=page]:bg-card aria-[current=page]:text-foreground aria-[current=page]:shadow-sm"
        >
          {label}
        </Link>
      ))}
    </nav>
  );
}
