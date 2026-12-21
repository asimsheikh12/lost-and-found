import { Banner } from "@/components/banner";
import { requireStaff } from "@/lib/staff-session";
import { LogItemForm } from "./log-item-form";
import { BackLink } from "@/components/back-link";

export default async function LogItemPage() {
  await requireStaff();
  return (
    <div className="py-6">
      <BackLink href="/staff">Staff home</BackLink>
      <Banner>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Log an item</h1>
        <p className="mt-2 text-sm text-sky-ink">
          Photograph wallets and ID documents from the outside only. Type what&apos;s inside into the note.
        </p>
      </Banner>
      <LogItemForm />
    </div>
  );
}
