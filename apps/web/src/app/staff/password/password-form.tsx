"use client";

import { useActionState } from "react";
import { button, input } from "@/components/sign-in-fields";
import { NewPasswordFields } from "@/components/new-password-fields";
import { changePasswordAction } from "../actions";

export function PasswordForm({ email, currentLabel }: { email: string; currentLabel: string }) {
  const [error, action, pending] = useActionState(changePasswordAction, null);
  return (
    <form action={action} className="mt-6 space-y-4">
      {error && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">
          {error}
        </p>
      )}
      {/* Tells the browser's password manager whose password to update. */}
      <input type="hidden" name="username" autoComplete="username" value={email} readOnly />
      <label className="block font-medium">
        {currentLabel}
        <input name="current" type="password" required autoComplete="current-password" className={input} />
      </label>
      <NewPasswordFields />
      <button disabled={pending} className={button}>
        {pending ? "Saving…" : "Save password"}
      </button>
    </form>
  );
}
