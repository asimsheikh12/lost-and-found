import type { Schemas } from "@repo/api-client";
import { ConfirmButton } from "@/components/confirm-button";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { requireStaff } from "@/lib/staff-session";
import { cancelAction, receiveAction, sendAction } from "./actions";

type Row = Schemas["TransferRow"];

const button = "rounded-lg border border-neutral-500 px-3 py-2 font-medium";
const input = "min-w-0 flex-1 rounded-lg border border-neutral-500 px-3 py-2";

function Item({ row, children }: { row: Row; children: React.ReactNode }) {
  return (
    <li className="py-4">
      <p className="font-medium">{row.summary}</p>
      <p className="text-sm text-neutral-600 dark:text-neutral-400">
        <span className="font-mono">{row.reference_code}</span>
        {row.shelf_location && <> · {row.shelf_location}</>}
        {row.sent_at ? <> · sent {formatDay(row.sent_at)}</> : <> · handed in {formatDay(row.handed_in_at)}</>}
        {row.overdue && <strong className="text-red-700 dark:text-red-400"> · overdue</strong>}
      </p>
      <div className="mt-2">{children}</div>
    </li>
  );
}

function ShelfForm({ action, label, question }: { action: (formData: FormData) => Promise<void>; label: string; question: string }) {
  return (
    <form action={action} className="flex gap-2">
      <input name="shelf_location" maxLength={50} placeholder="Shelf, such as Rack B, bin 3" aria-label="Shelf location" className={input} />
      <ConfirmButton question={question} className={button}>
        {label}
      </ConfirmButton>
    </form>
  );
}

export default async function TransfersPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  await requireStaff();
  const { error } = await searchParams;
  const { data, response } = await (await serverApi()).GET("/transfers");
  if (!data) throw new Error(`Transfers failed with ${response.status}`);

  return (
    <div className="py-6">
      <h1 className="text-2xl font-semibold">Transfers</h1>
      {error && (
        <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-red-900 dark:bg-red-950 dark:text-red-100">
          {error}
        </p>
      )}

      <h2 className="mt-6 text-lg font-semibold">Arriving here ({data.arriving.length})</h2>
      <ul className="divide-y divide-neutral-300 dark:divide-neutral-700">
        {data.arriving.map((row) => (
          <Item key={row.reference_code} row={row}>
            <p className="mb-2 text-sm">From {row.counter_name}</p>
            <ShelfForm action={receiveAction.bind(null, row.reference_code)} label="Received" question={`Mark ${row.reference_code} received at your counter?`} />
          </Item>
        ))}
      </ul>

      <h2 className="mt-6 text-lg font-semibold">Due to be sent ({data.due.length})</h2>
      <ul className="divide-y divide-neutral-300 dark:divide-neutral-700">
        {data.due.map((row) => (
          <Item key={row.reference_code} row={row}>
            <form action={sendAction.bind(null, row.reference_code, row.counter_id ?? "")}>
              <ConfirmButton question={`Mark ${row.reference_code} sent to ${row.counter_name}?`} className={button}>
                Mark sent to {row.counter_name}
              </ConfirmButton>
            </form>
          </Item>
        ))}
      </ul>

      <h2 className="mt-6 text-lg font-semibold">Sent, not arrived yet ({data.sent.length})</h2>
      <ul className="divide-y divide-neutral-300 dark:divide-neutral-700">
        {data.sent.map((row) => (
          <Item key={row.reference_code} row={row}>
            <p className="mb-2 text-sm">To {row.counter_name}</p>
            {row.overdue ? (
              <p className="text-sm">Overdue, so it can&apos;t be cancelled. A supervisor follows it up.</p>
            ) : (
              <ShelfForm
                action={cancelAction.bind(null, row.reference_code)}
                label="Cancel transfer"
                question={`Cancel the transfer of ${row.reference_code}? Only do this with the item back in your hands.`}
              />
            )}
          </Item>
        ))}
      </ul>
    </div>
  );
}
