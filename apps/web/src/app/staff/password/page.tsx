import { notFound, redirect } from "next/navigation";
import { BackLink } from "@/components/back-link";
import { StaffCard, StaffCardPage } from "@/components/staff-card";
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
    <StaffCardPage>
      {!first && <BackLink href="/staff">Staff home</BackLink>}
      <StaffCard
        title={first ? "Choose your password" : "Change your password"}
        intro={`${first ? "The password we emailed you only works until you choose your own. " : ""}Signed in as ${staff.username}.`}
      >
        <PasswordForm email={staff.username} />
        <form action={signOutAction} className="mt-6 text-center">
          <button className="underline underline-offset-4">Sign out</button>
        </form>
      </StaffCard>
    </StaffCardPage>
  );
}
