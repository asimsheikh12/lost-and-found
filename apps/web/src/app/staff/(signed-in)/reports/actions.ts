"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import type { LossFields } from "@/components/report-fields";
import { serverApi } from "@/lib/api";
import { formText } from "@/lib/form";
import { refusal } from "@/lib/passenger-session";
import { requireStaff } from "@/lib/staff-session";

// React empties a form after its action, so what was typed comes back in `fields`.
export type WalkInState = { fields: LossFields; network: string; error?: string };

export async function fileWalkInAction(_previous: WalkInState, formData: FormData): Promise<WalkInState> {
  await requireStaff();
  const fields = {
    text: formText(formData.get("text")),
    lost_on: formText(formData.get("lost_on")),
    lost_location: formText(formData.get("lost_location")),
  };
  const network = formText(formData.get("transit_operator_id")); // only on a supervisor's form
  const { data, error, response } = await (await serverApi()).POST("/lost-reports/assisted", {
    body: { ...fields, transit_operator_id: network || null },
  });
  if (data) redirect(`/staff/reports/${data.report_code}`);
  const message =
    response.status === 422
      ? "Check the form. The description needs at least 10 characters, and the date can't be in the future."
      : refusal(error).message;
  return { fields, network, error: message };
}

type Report = { id: string; code: string };

function done(report: Report, response: Response, error: unknown, keep = ""): void {
  if (!response.ok) {
    const message = response.status === 422 ? "Check what you typed and try again." : refusal(error).message;
    redirect(`/staff/reports/${report.code}?error=${encodeURIComponent(message)}${keep}`);
  }
  refresh();
}

export async function staffRenewAction(report: Report) {
  await requireStaff();
  const params = { path: { report_id: report.id } };
  const { response, error } = await (await serverApi()).POST("/lost-reports/{report_id}/staff-renew", { params });
  done(report, response, error);
}

export async function staffWithdrawAction(report: Report) {
  await requireStaff();
  const params = { path: { report_id: report.id } };
  const { response, error } = await (await serverApi()).POST("/lost-reports/{report_id}/staff-withdraw", { params });
  done(report, response, error);
}

export async function reportCodeAction(report: Report, formData: FormData) {
  await requireStaff();
  const email = formText(formData.get("email"));
  const { response, error } = await (await serverApi()).POST("/lost-reports/{report_id}/attach-email/code", {
    params: { path: { report_id: report.id } },
    body: { email },
  });
  done(report, response, error);
  redirect(`/staff/reports/${report.code}?code_sent=${encodeURIComponent(email)}`);
}

export async function attachEmailAction(report: Report, formData: FormData) {
  await requireStaff();
  const email = formText(formData.get("email"));
  const { response, error } = await (await serverApi()).POST("/lost-reports/{report_id}/attach-email", {
    params: { path: { report_id: report.id } },
    body: { email, code: formText(formData.get("code")).replace(/\s/g, "") },
  });
  // A wrong code has tries left, so keep the code box. Past a report limit the code is used up.
  const retry = response.status === 401 || response.status === 422;
  done(report, response, error, retry ? `&code_sent=${encodeURIComponent(email)}` : "");
  redirect(`/staff/reports/${report.code}`);
}
