"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { refusal } from "@/lib/passenger-session";
import { requireStaff } from "@/lib/staff-session";

export async function decideAction(candidateId: string, isMatch: boolean) {
  await requireStaff();
  const path = isMatch ? "/match-candidates/{candidate_id}/confirm" : "/match-candidates/{candidate_id}/dismiss";
  const { response, error } = await (await serverApi()).POST(path, { params: { path: { candidate_id: candidateId } } });
  if (!response.ok) redirect(`/staff/suggested-matches?error=${encodeURIComponent(refusal(error).message)}`);
  refresh();
}
