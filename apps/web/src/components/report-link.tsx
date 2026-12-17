"use client";

import Link from "next/link";

export const SEARCH_TEXT_KEY = "report-text";
// The assistant's chat, kept for this tab: coming back from an item's page, or a reload, shows it.
export const CHAT_KEY = "report-chat";

/** Opens the report form with the search text filled in. The text goes through sessionStorage, so
 * the report page's address never holds a description that might name someone. */
export function ReportLink({ text, children = "Tell us about it" }: { text: string | (() => string); children?: React.ReactNode }) {
  return (
    <Link href="/report" onClick={() => sessionStorage.setItem(SEARCH_TEXT_KEY, typeof text === "string" ? text : text())} className="font-medium underline">
      {children}
    </Link>
  );
}
