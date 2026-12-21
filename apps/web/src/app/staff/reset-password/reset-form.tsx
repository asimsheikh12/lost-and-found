"use client";

import { useActionState } from "react";
import { NewPasswordFields } from "@/components/new-password-fields";
import { button } from "@/components/sign-in-fields";
import { resetPasswordAction } from "../actions";

export function ResetForm({ token }: { token: string }) {
  const [error, action, pending] = useActionState(resetPasswordAction.bind(null, token), null);
  return (
    <form action={action} className="mt-6 space-y-4">
      {error && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">
          {error}
        </p>
      )}
      <NewPasswordFields />
      <button disabled={pending} className={button}>
        {pending ? "Saving…" : "Save password"}
      </button>
    </form>
  );
}
