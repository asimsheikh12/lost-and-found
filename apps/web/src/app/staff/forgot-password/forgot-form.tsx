"use client";

import { useActionState } from "react";
import { button, input } from "@/components/sign-in-fields";
import { forgotPasswordAction, type ForgotState } from "../actions";

export function ForgotForm() {
  const [state, action, pending] = useActionState<ForgotState, FormData>(forgotPasswordAction, {});
  if (state.sentTo) {
    return (
      <p role="status" className="mt-6 rounded-lg bg-accent p-3 text-accent-foreground">
        If <strong className="break-all">{state.sentTo}</strong> has a staff account, a link is on its way. It works once, for 30 minutes. If nothing arrives, check your spam folder or ask your supervisor.
      </p>
    );
  }
  return (
    <form action={action} className="mt-6 space-y-4">
      {state.error && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">
          {state.error}
        </p>
      )}
      <label className="block font-medium">
        Email
        <input name="email" type="email" required autoComplete="username" defaultValue={state.email} className={input} />
      </label>
      <button disabled={pending} className={button}>
        {pending ? "Sending…" : "Email me a link"}
      </button>
    </form>
  );
}
