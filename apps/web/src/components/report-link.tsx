"use client";

import Link from "next/link";

export const SEARCH_TEXT_KEY = "report-text";
// The assistant's chat, kept for this tab: coming back from an item's page, or a reload, shows it.
export const CHAT_KEY = "report-chat";

type Props = { text: string | (() => string); network?: string; lostOn?: string; children?: React.ReactNode; className?: string };

/** Opens the report form with the search text, network and day filled in. The text goes through
 * sessionStorage, so the report page's address never holds a description that might name someone. */
export function ReportLink({ text, network = "", lostOn = "", children = "Tell us about it", className = "font-medium underline" }: Props) {
  const picked = network || lostOn ? `?${new URLSearchParams({ network, lost_on: lostOn })}` : "";
  return (
    <Link href={`/report${picked}`} onClick={() => sessionStorage.setItem(SEARCH_TEXT_KEY, typeof text === "string" ? text : text())} className={className}>
      {children}
    </Link>
  );
}
