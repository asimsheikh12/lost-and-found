"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { refusal } from "@/lib/passenger-session";
import { requireStaff } from "@/lib/staff-session";

function done(response: Response, error: unknown): void {
  if (!response.ok) redirect(`/staff/transfers?error=${encodeURIComponent(refusal(error).message)}`);
  refresh();
}

export async function sendAction(referenceCode: string, destinationId: string) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/found-items/{reference_code}/transfer", {
    params: { path: { reference_code: referenceCode } },
    body: { destination_service_counter_id: destinationId },
  });
  done(response, error);
}

export async function receiveAction(referenceCode: string, formData: FormData) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/found-items/{reference_code}/receive", {
    params: { path: { reference_code: referenceCode } },
    body: { shelf_location: formText(formData.get("shelf_location")) || null },
  });
  done(response, error);
}

export async function cancelAction(referenceCode: string, formData: FormData) {
  await requireStaff();
  const { response, error } = await (await serverApi()).POST("/found-items/{reference_code}/transfer/cancel", {
    params: { path: { reference_code: referenceCode } },
    body: { shelf_location: formText(formData.get("shelf_location")) || null },
  });
  done(response, error);
}
