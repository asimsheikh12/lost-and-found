"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import type { Schemas } from "@repo/api-client";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { requireStaff } from "@/lib/staff-session";

type DetailKind = Schemas["HiddenDetailIn"]["detail_kind"];

// The API's message says which field to fix; the page shows it on this draft's card.
function showError(referenceCode: string, detail: unknown): never {
  const message = typeof detail === "string" ? detail : "That didn't save. Check the fields and try again.";
  redirect(`/staff/drafts?code=${encodeURIComponent(referenceCode)}&error=${encodeURIComponent(message)}`);
}

export type ConfirmState = { error: string; values: Record<string, string> } | null;

// Used with useActionState: a refused save returns the message and what staff typed.
export async function confirmDraftAction(
  referenceCode: string,
  _previous: ConfirmState,
  formData: FormData,
): Promise<ConfirmState> {
  await requireStaff();
  const field = (name: string) => formText(formData.get(name));
  const optional = (name: string) => field(name) || null;
  // Lines staff kept keep their kind; new lines are "other".
  const kinds = JSON.parse(field("hidden_kinds") || "{}") as Record<string, DetailKind>;
  const hidden_details = field("hidden_details")
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((value) => ({ detail_kind: kinds[value] ?? ("other" as const), value }));

  const { error, response } = await (await serverApi()).POST("/found-items/{reference_code}/confirm", {
    params: { path: { reference_code: referenceCode } },
    body: {
      category_slug: field("category_slug"),
      colour: optional("colour"),
      brand: optional("brand"),
      public_summary: field("public_summary"),
      found_location: field("found_location"),
      shelf_location: optional("shelf_location"),
      hidden_details,
      public_photo_id: optional("public_photo_id"),
    },
  });
  if (!response.ok) {
    const detail = error && "detail" in error ? error.detail : null;
    const names = ["category_slug", "colour", "brand", "public_summary", "found_location", "shelf_location", "hidden_details"];
    return {
      error: typeof detail === "string" ? detail : "That didn't save. Check the fields and try again.",
      values: Object.fromEntries(names.map((n) => [n, field(n)])),
    };
  }
  refresh();
  return null;
}

export async function voidDraftAction(referenceCode: string, formData: FormData) {
  await requireStaff();
  const { error, response } = await (await serverApi()).POST("/found-items/{reference_code}/void", {
    params: { path: { reference_code: referenceCode } },
    body: { reason: formText(formData.get("reason")) },
  });
  if (!response.ok) showError(referenceCode, error && "detail" in error ? error.detail : null);
  refresh();
}

export async function describeAgainAction(referenceCode: string) {
  await requireStaff();
  const { error, response } = await (await serverApi()).POST("/found-items/{reference_code}/describe-again", {
    params: { path: { reference_code: referenceCode } },
  });
  if (!response.ok) showError(referenceCode, error && "detail" in error ? error.detail : null);
  refresh();
}
