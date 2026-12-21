import { Banner } from "@/components/banner";
import Link from "next/link";
import { serverApi } from "@/lib/api";
import { todayInIndia } from "@/lib/format";
import { getPassenger } from "@/lib/passenger-session";
import { ReportForm } from "./report-form";

/** The report form, with the network and day from a search if there were any or, with ?chat=, filled
 * in from the assistant's draft for a last check. */
export default async function ReportPage({ searchParams }: { searchParams: Promise<Partial<Record<"chat" | "network" | "lost_on", string | string[]>>> }) {
  const { chat: id, network, lost_on } = await searchParams;
  const api = await serverApi();
  const [passenger, { data: counters, response }, chat] = await Promise.all([
    getPassenger(),
    api.GET("/service-counters"),
    // Not theirs, or gone: an empty form.
    typeof id === "string"
      ? api.GET("/assistant/conversations/{conversation_id}", { params: { path: { conversation_id: id } } }).then((r) => r.data)
      : undefined,
  ]);
  if (!counters) throw new Error(`Counters lookup failed with ${response.status}`);
  const networks = [...new Map(counters.map((c) => [c.operator_id, c.operator_name]))];
  const draft = chat?.draft;
  // If the assistant stopped before answering, its draft doesn't have their last message.
  const unread = chat?.messages.at(-1)?.role === "passenger" ? chat.messages.at(-1)?.text : undefined;
  const fields = {
    transit_operator_id: networks.find(([id, name]) => (draft ? name === draft.network : id === network))?.[0] ?? (networks.length === 1 ? networks[0]?.[0] : "") ?? "",
    text: [draft?.english_text, unread].filter(Boolean).join(" ").slice(0, 1000),
    lost_on: draft ? (draft.lost_on ?? "") : typeof lost_on === "string" ? lost_on : "",
    lost_location: draft?.lost_location ?? "",
    conversation_id: chat && typeof id === "string" ? id : "",
  };
  const understood = [
    draft?.category_slug?.replace("_", " "),
    draft?.colour,
    draft?.brand,
    ...Object.values(draft?.specific_details ?? {}),
  ].filter((x): x is string => Boolean(x));

  return (
    <article>
      <Banner>
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">{chat ? "Check your report" : "Tell us what you lost"}</h1>
        {chat ? (
          <>
            <p className="mt-2">This is what the assistant wrote down. Correct anything that&apos;s wrong or missing, then send it.</p>
            {understood.length > 0 && (
              <p className="mt-2">
                We&apos;ll look for: <strong className="font-medium">{understood.join(", ")}</strong>. If that&apos;s wrong, correct the description below and
                we&apos;ll read it again.
              </p>
            )}
            <Link href="/" className="mt-2 inline-block underline">
              Back to the chat
            </Link>
          </>
        ) : (
          <p className="mt-2">We&apos;ll check every item handed in against your report.</p>
        )}
      </Banner>
      <ReportForm key={fields.conversation_id} fields={fields} networks={networks} today={todayInIndia()} signedIn={passenger !== null} />
    </article>
  );
}
