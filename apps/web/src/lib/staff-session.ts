import { cache } from "react";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { Schemas } from "@repo/api-client";
import { serverApi } from "./api";
import { SESSION_COOKIE } from "./session";

export type Staff = Schemas["StaffMe"];

// Must match recovery_staff_session_hours in the API.
export const SESSION_HOURS = 12;

// cache: the layout and the page both ask during one request; the API is called once.
export const getStaff = cache(async (): Promise<Staff | null> => {
  if (!(await cookies()).has(SESSION_COOKIE)) return null;
  const { data } = await (await serverApi()).GET("/auth/staff/me");
  return data ?? null;
});

// Call this in every staff page and Server Action. A layout check alone doesn't protect them:
// layouts don't re-render on every navigation, and actions can be called directly.
export async function requireStaff(): Promise<Staff> {
  const staff = await getStaff();
  if (!staff) redirect("/staff/sign-in");
  if (staff.must_change_password) redirect("/staff/password");
  return staff;
}
