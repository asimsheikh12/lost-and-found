"use client";

import { createContext, useContext } from "react";
import { strings, type Language } from "@/lib/strings";

// English by default, so the staff pages, which have no provider, can share these components.
const LanguageContext = createContext<Language>("en");

/** Tells Client Components which language to use. It passes the language, not the strings: some
 * strings are functions, and the server can't send functions to the browser. */
export function LanguageProvider({ language, children }: { language: Language; children: React.ReactNode }) {
  return <LanguageContext value={language}>{children}</LanguageContext>;
}

export const useStrings = () => strings[useContext(LanguageContext)];
