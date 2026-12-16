import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { getSession, type Staff } from "./fake-data";

export const SESSION_COOKIE = "staff_session";
export const SESSION_HOURS = 12;

export async function getStaff(): Promise<Staff | null> {
  const sessionId = (await cookies()).get(SESSION_COOKIE)?.value;
  return sessionId ? getSession(sessionId) : null;
}

// Call this in every staff page and Server Action. A layout check alone doesn't protect them:
// layouts don't re-render on every navigation, and actions can be called directly.
export async function requireStaff(): Promise<Staff> {
  const staff = await getStaff();
  if (!staff) redirect("/staff/sign-in");
  return staff;
}
