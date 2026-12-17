"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import type { Schemas } from "@repo/api-client";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { refusal } from "@/lib/passenger-session";
import { requireStaff } from "@/lib/staff-session";
import type { AnswersState } from "@/components/answers-form";
import { answersBody } from "@/lib/answers";

type Approve = Schemas["Approve"];
type Reject = Schemas["Reject"];

function done(claimId: string, response: Response, error: unknown): void {
  if (!response.ok) {
    const message = response.status === 422 ? "Check the fields and try again." : refusal(error).message;
    redirect(`/staff/claims/${claimId}?error=${encodeURIComponent(message)}`);
  }
  refresh();
}

export async function decideWithoutAction(claimId: string) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/claims/{claim_id}/decide-without-recommendation", {
    params: { path: { claim_id: claimId } },
  });
  done(claimId, response, error);
}

export async function requestProofAction(claimId: string, formData: FormData) {
  await requireStaff();
  const keys = formData.getAll("proof").map(formText).filter(Boolean).map((v) => v.split("|")[0] ?? "");
  if (keys.length === 0) redirect(`/staff/claims/${claimId}?error=${encodeURIComponent("Tick what they need to bring.")}`);
  const { response, error } = await (await serverApi()).POST("/claims/{claim_id}/request-proof", {
    params: { path: { claim_id: claimId } },
    body: { proof_requested: keys },
  });
  done(claimId, response, error);
}

export async function approveAction(claimId: string, formData: FormData) {
  await requireStaff();
  // Each ticked box is "key|label": the key goes to the API, the label into the default reason.
  const ticked = formData.getAll("proof").map(formText).filter(Boolean).map((v) => v.split("|"));
  const proof = ticked.map(([key]) => key ?? "");
  const reason = formText(formData.get("decision_reason")) || ticked.map(([, label]) => label).join("; ");
  const body: Approve = {
    decision: "approve",
    decision_reason: reason,
    collector_name: formText(formData.get("collector_name")),
    collector_id_type: formText(formData.get("collector_id_type")) as Approve["collector_id_type"],
    collector_id_last4: formText(formData.get("collector_id_last4")),
    proof_items_checked: proof,
  };
  if (!body.decision_reason) {
    redirect(`/staff/claims/${claimId}?error=${encodeURIComponent("Tick the proof you checked, or write why you're approving.")}`);
  }
  const { response, error } = await (await serverApi()).POST("/claims/{claim_id}/decision", {
    params: { path: { claim_id: claimId } },
    body,
  });
  done(claimId, response, error);
}

export async function rejectAction(claimId: string, formData: FormData) {
  await requireStaff();
  const body: Reject = {
    decision: "reject",
    rejection_reason_code: formText(formData.get("rejection_reason_code")) as Reject["rejection_reason_code"],
    decision_reason: formText(formData.get("decision_reason")),
  };
  const { response, error } = await (await serverApi()).POST("/claims/{claim_id}/decision", {
    params: { path: { claim_id: claimId } },
    body,
  });
  done(claimId, response, error);
}

// A walk-in's answers, typed by staff. Used with useActionState, like the passenger's form.
export async function assistedAnswersAction(
  claimId: string,
  questionIds: string[],
  _previous: AnswersState,
  formData: FormData,
): Promise<AnswersState> {
  await requireStaff();
  const { body, values, notSure } = answersBody(questionIds, formData);
  if (!body) return { error: "Type every answer, or tick Not sure.", values, notSure };
  const { response, error } = await (await serverApi()).POST("/claims/{claim_id}/assisted-answers", {
    params: { path: { claim_id: claimId } },
    body,
  });
  if (!response.ok) return { error: refusal(error).message, values, notSure };
  refresh();
  return null;
}

export async function staffCollectorAction(claimId: string, formData: FormData) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/claims/{claim_id}/staff-collector", {
    params: { path: { claim_id: claimId } },
    body: { nominated_collector_name: formText(formData.get("nominated_collector_name")) || null },
  });
  done(claimId, response, error);
}

export async function staffReportAction(claimId: string, formData: FormData) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/claims/{claim_id}/staff-report", {
    params: { path: { claim_id: claimId } },
    body: { report_code: formText(formData.get("report_code")) },
  });
  done(claimId, response, error);
}

export async function walkInCodeAction(claimId: string, formData: FormData) {
  await requireStaff();
  const email = formText(formData.get("email"));
  const { response, error } = await (await serverApi()).POST("/claims/{claim_id}/walk-in-code", {
    params: { path: { claim_id: claimId } },
    body: { email },
  });
  done(claimId, response, error);
  redirect(`/staff/claims/${claimId}?code_sent=${encodeURIComponent(email)}`);
}

export async function verifyWalkInAction(claimId: string, formData: FormData) {
  await requireStaff();
  const email = formText(formData.get("email"));
  const { response, error } = await (await serverApi()).POST("/claims/{claim_id}/verify-walk-in", {
    params: { path: { claim_id: claimId } },
    body: { email, code: formText(formData.get("code")).replace(/\s/g, "") },
  });
  // Keep the code box on a mistake: the same code has tries left, and new codes are limited.
  if (!response.ok) {
    const message = encodeURIComponent(refusal(error).message);
    redirect(`/staff/claims/${claimId}?code_sent=${encodeURIComponent(email)}&error=${message}`);
  }
  refresh();
}
