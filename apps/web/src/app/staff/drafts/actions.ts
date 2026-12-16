"use server";

import { refresh } from "next/cache";
import { CATEGORIES, confirmDraft, describeAgain, voidDraft } from "@/lib/fake-data";

// A direct POST can send a file where we expect text; treat that as empty.
const text = (value: FormDataEntryValue | null) => (typeof value === "string" ? value.trim() : "");

// shortcut: no staff session check (fake data only), verify the staff session here before any real data
export async function confirmDraftAction(referenceCode: string, formData: FormData) {
  const field = (name: string) => text(formData.get(name));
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
  const reason = text(formData.get("reason"));
  if (!reason || reason.length > 500) {
    throw new Error("Voiding needs a reason of up to 500 characters.");
  }
  voidDraft(referenceCode, reason);
  refresh();
}

export async function describeAgainAction(referenceCode: string) {
  describeAgain(referenceCode);
  refresh();
}
