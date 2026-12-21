import Link from "next/link";
import { StaffCard, StaffCardPage } from "@/components/staff-card";
import { ResetForm } from "./reset-form";

export default async function ResetPasswordPage({ searchParams }: { searchParams: Promise<{ token?: string }> }) {
  const { token } = await searchParams;

  return (
    <StaffCardPage>
      <StaffCard title="Choose a new password">
        {token ? <ResetForm token={token} /> : <p>This link isn&apos;t complete. Open it again from the email.</p>}
        <p className="mt-6 text-center">
          <Link href="/staff/forgot-password" className="underline underline-offset-4">
            Ask for a new link
          </Link>
        </p>
      </StaffCard>
    </StaffCardPage>
  );
}
