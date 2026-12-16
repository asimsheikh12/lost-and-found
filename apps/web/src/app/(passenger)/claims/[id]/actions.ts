"use server";

import { refresh } from "next/cache";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { refusal } from "@/lib/passenger-session";

export type AnswersState = { error: string; values: Record<string, string>; notSure: string[] } | null;

// Used with useActionState: a refused send returns the message and what the claimant typed.
export async function answersAction(
  claimId: string,
  questionIds: string[],
  _previous: AnswersState,
  formData: FormData,
): Promise<AnswersState> {
  const values = Object.fromEntries(questionIds.map((id) => [id, formText(formData.get(`answer-${id}`))]));
  const notSure = questionIds.filter((id) => formData.get(`not-sure-${id}`) === "on");
  if (questionIds.some((id) => !values[id] && !notSure.includes(id))) {
    return { error: "Answer every question, or tick Not sure.", values, notSure };
  }
  const { response, error } = await (await serverApi()).POST("/claims/{claim_id}/answers", {
    params: { path: { claim_id: claimId } },
    body: {
      answers: questionIds.map((id) => ({ question_id: id, answer: notSure.includes(id) ? null : (values[id] ?? "") })),
    },
  });
  if (!response.ok) return { error: refusal(error).message, values, notSure };
  refresh();
  return null;
}

export async function withdrawAction(claimId: string) {
  await (await serverApi()).POST("/claims/{claim_id}/withdraw", { params: { path: { claim_id: claimId } } });
  refresh();
}
