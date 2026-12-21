import Link from "next/link";
import { redirect } from "next/navigation";
import { button, input } from "@/components/sign-in-fields";
import { StaffCard, StaffCardPage } from "@/components/staff-card";
import { getStaff } from "@/lib/staff-session";
import { signInAction } from "../actions";

export default async function SignInPage({ searchParams }: { searchParams: Promise<{ error?: string; reset?: string }> }) {
  if (await getStaff()) redirect("/staff");
  const { error, reset } = await searchParams;

  return (
    <StaffCardPage>
      <StaffCard title="Staff sign in" intro="For people who work at the lost and found counters.">
        {error && (
          <p role="alert" className="mb-4 rounded-lg bg-red-50 p-3 text-red-800">
            {error === "tries"
              ? "There were too many tries to sign in. Wait a while and try again, or ask your supervisor."
              : "Those sign-in details don't match. Try again, or ask your supervisor if you can't sign in."}
          </p>
        )}
        {reset && !error && (
          <p role="status" className="mb-4 rounded-lg bg-accent p-3 text-accent-foreground">
            Your password is changed. Sign in with the new one.
          </p>
        )}
        <form action={signInAction} className="space-y-4">
          <label className="block font-medium">
            Email or username
            <input name="username" required autoComplete="username" autoCapitalize="none" spellCheck={false} className={input} />
          </label>
          <label className="block font-medium">
            Password
            <input name="password" type="password" required autoComplete="current-password" className={input} />
          </label>
          <button className={button}>Sign in</button>
        </form>
        <p className="mt-6 text-center">
          <Link href="/staff/forgot-password" className="underline underline-offset-4">
            Forgot your password?
          </Link>
        </p>
      </StaffCard>
      <p className="mt-6 text-center text-sm text-muted-foreground">
        Lost something?{" "}
        <Link href="/" className="underline underline-offset-4 hover:text-foreground">
          Search or report it here
        </Link>
      </p>
    </StaffCardPage>
  );
}
