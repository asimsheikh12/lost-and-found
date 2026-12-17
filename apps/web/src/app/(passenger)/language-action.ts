"use server";

import { cookies } from "next/headers";
import { LANGUAGE_COOKIE } from "@/lib/language";

/** Remembers the language for a year. Setting the cookie re-renders the page the visitor is on. */
export async function setLanguageAction(language: string) {
  (await cookies()).set(LANGUAGE_COOKIE, language === "hi" ? "hi" : "en", {
    maxAge: 365 * 24 * 60 * 60,
    sameSite: "lax",
    path: "/",
  });
}
