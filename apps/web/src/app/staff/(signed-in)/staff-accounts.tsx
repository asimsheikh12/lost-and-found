import { ConfirmButton } from "@/components/confirm-button";
import { serverApi } from "@/lib/api";
import { deactivateAction } from "./staff-actions";
import { AddStaffForm, NewPasswordForm } from "./staff-forms";

const button = "rounded-lg border border-input bg-card px-3 py-1 text-sm font-medium";

/** The supervisor's part of the staff home page: who works at their counters, and adding someone. */
export async function StaffAccounts({ me, error }: { me: string; error?: string }) {
  const { data, response } = await (await serverApi()).GET("/supervisor/staff-accounts");
  if (!data) throw new Error(`Staff accounts failed with ${response.status}`);

  return (
    <section className="mt-8">
      <h2 className="text-lg font-semibold">Staff accounts ({data.staff.length})</h2>
      {error && (
        <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-red-900">
          {error}
        </p>
      )}
      <ul className="mt-2 divide-y divide-border rounded-2xl border bg-card px-4">
        {data.staff.map((member) => (
          <li key={member.id} className="flex flex-wrap items-center gap-2 py-3">
            <span className="w-full break-words sm:w-auto sm:flex-1">
              {member.username}
              <span className="block text-sm text-muted-foreground">
                {member.counter_name ?? "Supervisor"}
                {member.username === me && " · you"}
                {!member.is_active && " · deactivated"}
              </span>
            </span>
            {member.is_active && member.role === "counter_staff" && (
              <NewPasswordForm id={member.id} username={member.username} className={button} />
            )}
            {member.is_active && member.username !== me && (
              <form action={deactivateAction.bind(null, member.id)}>
                <ConfirmButton
                  danger
                  question={`Deactivate ${member.username}? They're signed out at once and there's no way to turn the account back on here.`}
                  className={button}
                >
                  Deactivate
                </ConfirmButton>
              </form>
            )}
          </li>
        ))}
      </ul>
      <AddStaffForm counters={data.counters} />
    </section>
  );
}
