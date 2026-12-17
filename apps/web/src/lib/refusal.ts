// Apart from passenger-session.ts, which only works on the server: the chat needs it in the browser.
import type { Schemas } from "@repo/api-client";

type Refusal = { code?: string; message: string; claim_id?: string | null; reports?: Schemas["ReportChoice"][] };

/** The message of a typed API refusal ({detail: {code, message}}) or a plain one ({detail}). */
export function refusal(error: unknown): Refusal {
  const detail = typeof error === "object" && error !== null && "detail" in error ? error.detail : null;
  if (typeof detail === "string") return { message: detail };
  if (typeof detail === "object" && detail !== null && "message" in detail && typeof detail.message === "string") {
    return detail as Refusal;
  }
  return { message: "That didn't work. Try again in a minute." };
}
