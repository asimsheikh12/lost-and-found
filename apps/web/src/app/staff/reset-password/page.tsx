import Link from "next/link";
import { ResetForm } from "./reset-form";

export default async function ResetPasswordPage({ searchParams }: { searchParams: Promise<{ token?: string }> }) {
  const { token } = await searchParams;

  return (
    <div className="mx-auto max-w-sm px-4 py-16">
      <h1 className="text-2xl font-semibold">Choose a new password</h1>
      {token ? <ResetForm token={token} /> : <p className="mt-4">This link isn&apos;t complete. Open it again from the email.</p>}
      <Link href="/staff/forgot-password" className="mt-6 inline-block underline underline-offset-4">
        Ask for a new link
      </Link>
    </div>
  );
}
