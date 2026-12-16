"use server";

import { refresh } from "next/cache";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import type { AnswersState } from "@/components/answers-form";
import { refusal } from "@/lib/passenger-session";
import { answersBody } from "@/lib/answers";

// Used with useActionState: a refused send returns the message and what the claimant typed.
export async function answersAction(
  claimId: string,
  questionIds: string[],
  _previous: AnswersState,
  formData: FormData,
): Promise<AnswersState> {
  const { body, values, notSure } = answersBody(questionIds, formData);
  if (!body) return { error: "Answer every question, or tick Not sure.", values, notSure };
  const { response, error } = await (await serverApi()).POST("/claims/{claim_id}/answers", {
    params: { path: { claim_id: claimId } },
    body,
  });
  if (!response.ok) return { error: refusal(error).message, values, notSure };
  refresh();
  return null;
}

export async function withdrawAction(claimId: string) {
  await (await serverApi()).POST("/claims/{claim_id}/withdraw", { params: { path: { claim_id: claimId } } });
  refresh();
}

export async function collectorAction(claimId: string, formData: FormData) {
  await (await serverApi()).PATCH("/claims/{claim_id}/collector", {
    params: { path: { claim_id: claimId } },
    body: { nominated_collector_name: formText(formData.get("nominated_collector_name")) || null },
  });
  refresh();
}
