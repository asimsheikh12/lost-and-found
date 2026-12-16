import Link from "next/link";
import { serverApi } from "@/lib/api";
import { getPassenger } from "@/lib/passenger-session";

const STATUS: Record<string, string> = {
  awaiting_answers: "Answer the questions",
  judging_answers: "Checking your answers",
  awaiting_staff_decision: "Go to the counter",
  approved: "Returned to you",
  rejected: "Not approved",
  withdrawn: "Withdrawn",
  expired_unanswered: "Closed, questions not answered",
  expired_no_show: "Closed, not collected in time",
  closed_item_unavailable: "Closed, handed over at the counter",
};

const dateFormat = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "long", timeZone: "Asia/Kolkata" });

export default async function MePage() {
  const passenger = await getPassenger();
  if (!passenger) {
    return (
      <article className="py-8">
        <h1 className="text-2xl font-semibold">Your claims</h1>
        <p className="mt-2">
          You&apos;ll sign in with your email when you claim an item.{" "}
          <Link href="/" className="underline">
            Search for what you lost
          </Link>
          .
        </p>
      </article>
    );
  }
  const { data: claims, response } = await (await serverApi()).GET("/claims/mine");
  if (!claims) throw new Error(`Claims lookup failed with ${response.status}`);

  return (
    <article className="py-8">
      <h1 className="text-2xl font-semibold">Your claims</h1>
      <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">Signed in as {passenger.email}</p>
      {claims.length === 0 ? (
        <p className="mt-4">
          No claims yet.{" "}
          <Link href="/" className="underline">
            Search for what you lost
          </Link>
          .
        </p>
      ) : (
        <ul className="mt-4 divide-y divide-neutral-200 dark:divide-neutral-800">
          {claims.map((c) => (
            <li key={c.id}>
              <Link href={`/claims/${c.id}`} className="flex items-baseline justify-between gap-4 py-3">
                <span>
                  <span className="block">{c.item.summary}</span>
                  <span className="font-mono text-sm">{c.claim_code}</span>
                  <span className="text-sm text-neutral-600 dark:text-neutral-400">
                    {" "}
                    · started {dateFormat.format(new Date(c.started_at))}
                  </span>
                </span>
                <span className="shrink-0 text-sm font-medium">{STATUS[c.status] ?? c.status}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}
