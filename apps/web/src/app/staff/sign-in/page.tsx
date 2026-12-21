import Link from "next/link";
import { redirect } from "next/navigation";
import { getStaff } from "@/lib/staff-session";
import { signInAction } from "../actions";

const input = "mt-1 w-full rounded-lg border border-input bg-card px-3 py-3 text-lg";

export default async function SignInPage({ searchParams }: { searchParams: Promise<{ error?: string; reset?: string }> }) {
  if (await getStaff()) redirect("/staff");
  const { error, reset } = await searchParams;

  return (
    <div className="mx-auto max-w-sm px-4 py-16">
      <h1 className="text-2xl font-semibold">Staff sign in</h1>
      <p className="mt-1 text-sm text-muted-foreground">
        Lost and found counters. Looking for something you lost?{" "}
        <Link href="/" className="underline underline-offset-4 hover:text-foreground">
          Search here
        </Link>
        .
      </p>
      {error && (
        <p role="alert" className="mt-4 rounded-lg bg-red-50 p-3 text-red-800">
          {error === "tries"
            ? "There were too many tries to sign in. Wait a while and try again, or ask your supervisor."
            : "Those sign-in details don't match. Try again, or ask your supervisor if you can't sign in."}
        </p>
      )}
      {reset && !error && (
        <p role="status" className="mt-4 rounded-lg bg-accent p-3 text-accent-foreground">
          Your password is changed. Sign in with the new one.
        </p>
      )}
      <form action={signInAction} className="mt-6 space-y-4">
        <div>
          <label htmlFor="username" className="font-medium">
            Email or username
          </label>
          <input id="username" name="username" required autoComplete="username" autoCapitalize="none" spellCheck={false} className={input} />
        </div>
        <div>
          <label htmlFor="password" className="font-medium">
            Password
          </label>
          <input id="password" name="password" type="password" required autoComplete="current-password" className={input} />
        </div>
        <button type="submit" className="w-full rounded-lg bg-primary py-3 text-lg font-semibold text-primary-foreground">
          Sign in
        </button>
      </form>
      <Link href="/staff/forgot-password" className="mt-4 inline-block underline underline-offset-4">
        Forgot your password?
      </Link>
    </div>
  );
}
