import { requireStaff } from "@/lib/staff-session";
import { LogItemForm } from "./log-item-form";

export default async function LogItemPage() {
  await requireStaff();
  return (
    <div className="py-6">
      <h1 className="text-2xl font-semibold">Log an item</h1>
      <p className="mt-2 text-sm text-neutral-600 dark:text-neutral-400">
        Photograph wallets and ID documents from the outside only. Type what&apos;s inside into the note.
      </p>
      <LogItemForm />
    </div>
  );
}
