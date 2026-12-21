import { notFound, redirect } from "next/navigation";
import { BackLink } from "@/components/back-link";
import { getStaff } from "@/lib/staff-session";
import { signOutAction } from "../actions";
import { PasswordForm } from "./password-form";

// Outside (signed-in): someone with an emailed password can open this page and nothing else.
export default async function PasswordPage() {
  const staff = await getStaff();
  if (!staff) redirect("/staff/sign-in");
  if (staff.role === "supervisor") notFound(); // theirs is in the server's settings
  const first = staff.must_change_password;

  return (
    <div className="mx-auto max-w-sm px-4 py-16">
      {!first && <BackLink href="/staff">Staff home</BackLink>}
      <h1 className="text-2xl font-semibold">{first ? "Choose your password" : "Change your password"}</h1>
      <p className="mt-1 break-words text-sm text-muted-foreground">
        {first && "The password we emailed you only works until you choose your own. "}
        Signed in as {staff.username}.
      </p>
      <PasswordForm email={staff.username} currentLabel={first ? "Password from the email" : "Current password"} />
      <form action={signOutAction} className="mt-4 text-center">
        <button className="underline underline-offset-4">Sign out</button>
      </form>
    </div>
  );
}
