"use client";

import Link from "next/link";
import { useStrings } from "./language-provider";

export const SEARCH_TEXT_KEY = "report-text";

/** Opens the report form with the search text filled in. The text goes through sessionStorage, so
 * the report page's address never holds a description that might name someone. */
export function ReportLink({ text }: { text: string }) {
  return (
    <Link href="/report" onClick={() => sessionStorage.setItem(SEARCH_TEXT_KEY, text)} className="font-medium underline">
      {useStrings().tellUs}
    </Link>
  );
}
