import { cookies } from "next/headers";
import { formatTime } from "./format";
import { refusal } from "./passenger-session";
import { strings, type Language } from "./strings";

export const LANGUAGE_COOKIE = "lang";

export async function getLanguage(): Promise<Language> {
  return (await cookies()).get(LANGUAGE_COOKIE)?.value === "hi" ? "hi" : "en";
}

/** The passenger page labels in the visitor's language, for Server Components and Server Actions. */
export const getStrings = async () => strings[await getLanguage()];

/** Why the API said no, in the visitor's language where we have the words. */
export async function refusalText(error: unknown, response: Response) {
  const { code, message, try_again_at } = refusal(error);
  const t = await getStrings();
  if (try_again_at) return t.reportLimit(formatTime(try_again_at, t.locale));
  return t.refusals[code ?? response.status] ?? message;
}
