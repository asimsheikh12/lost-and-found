"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import type { Schemas } from "@repo/api-client";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { refusal } from "@/lib/passenger-session";
import { requireStaff } from "@/lib/staff-session";

function done(ref: string, response: Response, error: unknown): void {
  if (!response.ok) redirect(`/staff/found-items/${ref}?error=${encodeURIComponent(refusal(error).message)}`);
  refresh();
}

const path = (ref: string) => ({ params: { path: { reference_code: ref } } });

export async function markMissingAction(ref: string) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/found-items/{reference_code}/mark-missing", path(ref));
  done(ref, response, error);
}

export async function markFoundAction(ref: string) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/found-items/{reference_code}/mark-found", path(ref));
  done(ref, response, error);
}

export async function showPhotoAction(ref: string, photo_id: string | null) {
  await requireStaff();
  const { response, error } = await (await serverApi()).PUT("/found-items/{reference_code}/public-photo", { ...path(ref), body: { photo_id } });
  done(ref, response, error);
}

export async function resumeClaimsAction(ref: string) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/found-items/{reference_code}/resume-claims", path(ref));
  done(ref, response, error);
}

export async function disposeAction(ref: string, formData: FormData) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/found-items/{reference_code}/dispose", {
    ...path(ref),
    body: { reason: formText(formData.get("reason")), method: formText(formData.get("method")) as Schemas["Dispose"]["method"] },
  });
  done(ref, response, error);
}

export async function voidDuplicateAction(ref: string, formData: FormData) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/found-items/{reference_code}/void", {
    ...path(ref),
    body: { reason: formText(formData.get("reason")), duplicate_of: formText(formData.get("duplicate_of")) },
  });
  done(ref, response, error);
}

export async function startWalkInAction(ref: string, formData: FormData) {
  await requireStaff();
  const { data, response, error } = await (await serverApi()).POST("/found-items/{reference_code}/assisted-claims", {
    ...path(ref),
    body: { nominated_collector_name: formText(formData.get("nominated_collector_name")) || null },
  });
  done(ref, response, error);
  if (data) redirect(`/staff/claims/${data.id}`);
}
