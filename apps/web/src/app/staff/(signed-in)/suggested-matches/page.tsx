import { Banner } from "@/components/banner";
import Link from "next/link";
import { ConfirmButton } from "@/components/confirm-button";
import { serverApi } from "@/lib/api";
import { formatDay } from "@/lib/format";
import { requireStaff } from "@/lib/staff-session";
import { decideAction } from "./actions";
import { BackLink } from "@/components/back-link";

const button = "rounded-lg border border-input bg-card px-3 py-2 font-medium";
const muted = "text-sm text-muted-foreground";

export default async function SuggestedMatchesPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  await requireStaff();
  const { error } = await searchParams;
  const { data: matches, response } = await (await serverApi()).GET("/match-candidates");
  if (!matches) throw new Error(`Suggested matches failed with ${response.status}`);

  return (
    <div className="py-6">
      <BackLink href="/staff">Staff home</BackLink>
      <Banner>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Suggested matches</h1>
        <p className="mt-1">Could the item be what the passenger lost? If so, we&apos;ll tell them where it is. They still have to prove it&apos;s theirs.</p>
      </Banner>
      {error && (
        <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-red-900">
          {error}
        </p>
      )}
      {matches.length === 0 && <p className="mt-4">Nothing to compare right now.</p>}
      <ul className="mt-4 space-y-4">
        {matches.map((m) => (
          <li key={m.id} className="rounded-2xl border bg-card p-4">
            <h2 className={muted}>Found item</h2>
            <p className="font-medium">
              <Link href={`/staff/found-items/${m.reference_code}`} className="underline">
                {m.summary}
              </Link>
            </p>
            <p className={muted}>
              <span className="font-mono">{m.reference_code}</span> · {m.found_location} · handed in {formatDay(m.handed_in_at)}
              {m.shelf_location && <> · {m.shelf_location}</>}
            </p>

            <h2 className={`mt-3 ${muted}`}>Lost report</h2>
            <p className="break-words">{m.report_text ?? m.report_english_text}</p>
            {m.report_text && m.report_english_text && m.report_english_text !== m.report_text && (
              <p className={`break-words ${muted}`}>In English: {m.report_english_text}</p>
            )}
            <p className={muted}>
              {m.lost_on ? <>Lost {formatDay(m.lost_on)}</> : "No date given"}
              {m.lost_location && <> · {m.lost_location}</>}
            </p>

            <p className="mt-3">{m.reason ?? <strong>Model check failed, compare these yourself.</strong>}</p>
            {m.reported_after_hand_in && (
              <p className={`mt-1 ${muted}`}>
                This report came after the item was handed in. Compare only what the public can see, not the hidden details, so nobody can test guesses.
              </p>
            )}

            <div className="mt-3 flex flex-wrap gap-2">
              <form action={decideAction.bind(null, m.id, true)}>
                <ConfirmButton question={`Tell the passenger about ${m.reference_code}? This can't be undone.`} className={button}>
                  Could be theirs
                </ConfirmButton>
              </form>
              <form action={decideAction.bind(null, m.id, false)}>
                <ConfirmButton question={`Not a match? ${m.reference_code} won't be suggested for this report again.`} className={button}>
                  Not a match
                </ConfirmButton>
              </form>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
