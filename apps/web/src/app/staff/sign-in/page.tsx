import { redirect } from "next/navigation";
import { getStaff } from "@/lib/staff-session";
import { signInAction } from "../actions";

const input = "mt-1 w-full rounded-lg border border-neutral-500 px-3 py-3 text-lg";

export default async function SignInPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  if (await getStaff()) redirect("/staff");
  const { error } = await searchParams;

  return (
    <div className="mx-auto max-w-sm px-4 py-16">
      <h1 className="text-2xl font-semibold">Staff sign in</h1>
      <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">Lost and found counters</p>
      {error && (
        <p role="alert" className="mt-4 rounded-lg bg-red-50 p-3 text-red-800 dark:bg-red-950 dark:text-red-300">
          {error === "tries"
            ? "There were too many tries to sign in. Wait a while and try again, or ask your supervisor."
            : "That username and password don't match. Try again, or ask your supervisor if you can't sign in."}
        </p>
      )}
      <form action={signInAction} className="mt-6 space-y-4">
        <div>
          <label htmlFor="username" className="font-medium">
            Username
          </label>
          <input id="username" name="username" required autoComplete="username" autoCapitalize="none" spellCheck={false} className={input} />
        </div>
        <div>
          <label htmlFor="password" className="font-medium">
            Password
          </label>
          <input id="password" name="password" type="password" required autoComplete="current-password" className={input} />
        </div>
        <button type="submit" className="w-full rounded-lg bg-neutral-900 py-3 text-lg font-semibold text-white dark:bg-white dark:text-neutral-900">
          Sign in
        </button>
      </form>
    </div>
  );
}
