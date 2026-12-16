"use server";

import { refresh } from "next/cache";
import { CATEGORIES, confirmDraft, describeAgain, voidDraft } from "@/lib/fake-data";
import { formText } from "@/lib/form";
import { requireStaff } from "@/lib/staff-session";

export async function confirmDraftAction(referenceCode: string, formData: FormData) {
  await requireStaff();
  const field = (name: string) => formText(formData.get(name));
  const optional = (name: string) => field(name) || null;

  const category = field("category_slug");
  const summary = field("public_summary");
  const foundLocation = field("found_location");
  // The page enforces these too, but a Server Action can be called directly, so check again here.
  if (!CATEGORIES.includes(category) || !summary || summary.length > 200 || !foundLocation) {
    throw new Error("A draft needs a category, a summary of up to 200 characters and where it was found.");
  }

  confirmDraft(referenceCode, {
    category_slug: category,
    colour: optional("colour"),
    brand: optional("brand"),
    public_summary: summary,
    found_location: foundLocation,
    shelf_location: optional("shelf_location"),
    hidden_details: field("hidden_details")
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean),
  });
  refresh();
}

export async function voidDraftAction(referenceCode: string, formData: FormData) {
  await requireStaff();
  const reason = formText(formData.get("reason"));
  if (!reason || reason.length > 500) {
    throw new Error("Voiding needs a reason of up to 500 characters.");
  }
  voidDraft(referenceCode, reason);
  refresh();
}

export async function describeAgainAction(referenceCode: string) {
  await requireStaff();
  describeAgain(referenceCode);
  refresh();
}
