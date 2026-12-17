import { cache } from "react";
import { cookies } from "next/headers";
import type { Schemas } from "@repo/api-client";
import { serverApi } from "./api";
import { SESSION_COOKIE } from "./session";

export { refusal } from "./refusal";

// Must match recovery_public_session_days in the API.
export const PASSENGER_SESSION_DAYS = 30;

/** The signed-in passenger, or null. A staff session counts as signed out here. */
export const getPassenger = cache(async (): Promise<Schemas["PassengerMe"] | null> => {
  if (!(await cookies()).has(SESSION_COOKIE)) return null;
  const { data } = await (await serverApi()).GET("/auth/public/me");
  return data ?? null;
});
