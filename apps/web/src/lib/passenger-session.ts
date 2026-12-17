import { cache } from "react";
import { cookies } from "next/headers";
import type { Schemas } from "@repo/api-client";
import { serverApi } from "./api";
import { SESSION_COOKIE } from "./session";

// Must match recovery_public_session_days in the API.
export const PASSENGER_SESSION_DAYS = 30;

/** The signed-in passenger, or null. A staff session counts as signed out here. */
export const getPassenger = cache(async (): Promise<Schemas["PassengerMe"] | null> => {
  if (!(await cookies()).has(SESSION_COOKIE)) return null;
  const { data } = await (await serverApi()).GET("/auth/public/me");
  return data ?? null;
});

type Refusal = {
  code?: string;
  message: string;
  claim_id?: string | null;
  reports?: Schemas["ReportChoice"][];
  try_again_at?: string | null;
};

/** The message of a typed API refusal ({detail: {code, message}}) or a plain one ({detail}). */
export function refusal(error: unknown): Refusal {
  const detail = typeof error === "object" && error !== null && "detail" in error ? error.detail : null;
  if (typeof detail === "string") return { message: detail };
  if (typeof detail === "object" && detail !== null && "message" in detail && typeof detail.message === "string") {
    return detail as Refusal;
  }
  return { message: "That didn't work. Try again in a minute." };
}
