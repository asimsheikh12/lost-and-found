import { BackLink } from "@/components/back-link";
import { ForgotForm } from "./forgot-form";

export default function ForgotPasswordPage() {
  return (
    <div className="mx-auto max-w-sm px-4 py-16">
      <BackLink href="/staff/sign-in">Staff sign in</BackLink>
      <h1 className="text-2xl font-semibold">Forgot your password?</h1>
      <p className="mt-1 text-sm text-muted-foreground">
        We&apos;ll email you a link to choose a new one. If you&apos;re the supervisor, your password is in the server&apos;s settings, so change it there.
      </p>
      <ForgotForm />
    </div>
  );
}
