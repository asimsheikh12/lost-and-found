import { BackLink } from "@/components/back-link";
import { StaffCard, StaffCardPage } from "@/components/staff-card";
import { ForgotForm } from "./forgot-form";

export default function ForgotPasswordPage() {
  return (
    <StaffCardPage>
      <BackLink href="/staff/sign-in">Staff sign in</BackLink>
      <StaffCard
        title="Forgot your password?"
        intro="We'll email you a link to choose a new one. If you're the supervisor, your password is in the server's settings, so change it there."
      >
        <ForgotForm />
      </StaffCard>
    </StaffCardPage>
  );
}
