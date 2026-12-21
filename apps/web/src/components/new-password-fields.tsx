import { input } from "@/components/sign-in-fields";

/** The new password, typed twice. The action compares them. */
export function NewPasswordFields() {
  return (
    <>
        <label className="block font-medium">
          New password
          <input name="chosen" type="password" required minLength={12} maxLength={200} autoComplete="new-password" className={input} />
          <span className="text-sm font-normal text-muted-foreground">At least 12 characters</span>
        </label>
        <label className="block font-medium">
          New password again
          <input name="again" type="password" required autoComplete="new-password" className={input} />
        </label>
    </>
  );
}
