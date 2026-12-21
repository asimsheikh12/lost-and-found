"use client";

import { useActionState } from "react";
import type { Schemas } from "@repo/api-client";
import { ConfirmButton } from "@/components/confirm-button";
import { button, input } from "@/components/sign-in-fields";
import { createStaffAction, newPasswordAction, type StaffState } from "./staff-actions";

function Outcome({ state }: { state: StaffState }) {
  if (state.error) {
    return (
      <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">
        {state.error}
      </p>
    );
  }
  if (!state.sentTo) return null;
  return (
    <p role="status" className="rounded-lg bg-accent p-3 text-accent-foreground">
      We emailed the sign-in details to <strong className="break-all">{state.sentTo}</strong>. They&apos;ll choose their own password when they sign in.
    </p>
  );
}

export function AddStaffForm({ counters }: { counters: Schemas["CounterChoice"][] }) {
  const [state, action, pending] = useActionState<StaffState, FormData>(createStaffAction, {});
  return (
    <form action={action} className="mt-4 space-y-4 rounded-lg border border-border bg-card p-4">
      <h3 className="font-semibold">Add a staff member</h3>
      <Outcome state={state} />
      <label className="block font-medium">
        Email
        <input
          name="email"
          type="email"
          required
          maxLength={254}
          autoComplete="off"
          defaultValue={state.email}
          className={input}
        />
      </label>
      <label className="block font-medium">
        Counter
        {/* key: React resets a select to its first defaultValue after an action */}
        <select key={state.counter} name="counter" required defaultValue={state.counter ?? ""} className={input}>
          <option value="" disabled>
            Choose a counter
          </option>
          {counters.map((c) => (
            <option key={c.id} value={c.id}>
              {c.display_name}
            </option>
          ))}
        </select>
      </label>
      <button disabled={pending} className={button}>
        {pending ? "Adding…" : "Add staff member"}
      </button>
    </form>
  );
}

export function NewPasswordForm({ id, username, className }: { id: string; username: string; className: string }) {
  const [state, action] = useActionState<StaffState>(() => newPasswordAction(id, username), {});
  return (
    <form action={action} className="contents">
      <ConfirmButton question={`Email ${username} a new password? The old one stops working and they're signed out.`} className={className}>
        New password
      </ConfirmButton>
      <div className="order-last w-full empty:hidden">
        <Outcome state={state} />
      </div>
    </form>
  );
}
