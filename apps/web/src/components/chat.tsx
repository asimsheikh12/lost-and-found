"use client";

import { Bot, SendHorizontal } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { readEvents, type Schemas } from "@repo/api-client";
import { ItemCard } from "@/components/item-card";
import { ReportCard } from "@/components/report-card";
import { CHAT_KEY, ReportLink, SEARCH_TEXT_KEY } from "@/components/report-link";
import { Button } from "@/components/ui/button";
import { browserApi } from "@/lib/browser-api";
import { refusal } from "@/lib/refusal";
import { cn } from "@/lib/utils";

const bubble = "w-fit max-w-[min(85%,36rem)] rounded-2xl px-4 py-2.5 break-words whitespace-pre-line";
const theirs = cn(bubble, "ml-auto rounded-br-md bg-primary text-primary-foreground");
const ours = cn(bubble, "rounded-bl-md border bg-card");

const STARTERS = ["phone", "wallet", "bag", "keys", "umbrella", "ID card"];

/** The prompt has the assistant ask "Which network did you lose it on?" */
const ASKS_NETWORK = /\bwhich (\w+ ){0,3}network\b[^.!?]*\?/i;

type Message = { role: "passenger" | "assistant"; text: string; items?: Schemas["ItemSummary"][] };

/** The report assistant. Its opening line is fixed text: the model is first asked when they answer. */
export function Chat({ networks, signedIn }: { networks: [id: string, name: string][]; signedIn: boolean }) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [chatId, setChatId] = useState("");
  const [failed, setFailed] = useState(false); // the last message has no answer
  const [report, setReport] = useState<Schemas["ReportDraft"] | null>(null); // once the assistant shows it
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const busyRef = useRef(false);
  const textRef = useRef<HTMLInputElement>(null);
  const log = useRef<HTMLUListElement>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const searched = sessionStorage.getItem(SEARCH_TEXT_KEY);
    sessionStorage.removeItem(SEARCH_TEXT_KEY);
    if (searched && textRef.current) textRef.current.value = searched;
    const id = sessionStorage.getItem(CHAT_KEY);
    if (!id) return;
    void browserApi
      .GET("/assistant/conversations/{conversation_id}", { params: { path: { conversation_id: id } } })
      .then(({ data, response }) => {
        if (response.status === 404) sessionStorage.removeItem(CHAT_KEY);
        if (!data) return;
        setMessages((now) => (now.length > 0 ? now : data.messages));
        setChatId(id);
        setFailed(data.failed);
        if (data.ready) setReport(data.draft);
      })
      .catch(() => setError("We couldn't load your chat. Reload the page to try again."));
  }, []);

  useEffect(() => {
    if (messages.length === 0) return; // a first visit stays at the top of the page
    log.current?.scrollTo({ top: log.current.scrollHeight });
    end.current?.scrollIntoView({ block: "nearest" }); // a long reply mustn't push the message box off the screen
  }, [messages, report, busy, sent]); // busy, because the network buttons come once the reply is complete

  /** Adds to the reply being written, which is always the last message. */
  function addToReply(more: string, items: Schemas["ItemSummary"][]) {
    setMessages((all) => {
      const reply = all.at(-1);
      if (reply?.role !== "assistant") return all;
      return [...all.slice(0, -1), { ...reply, text: reply.text + more, items: [...(reply.items ?? []), ...items] }];
    });
  }

  function send(event: FormEvent) {
    event.preventDefault();
    const message = textRef.current?.value.trim();
    if (message) void ask(message);
  }

  /** With `again`, for a message the model couldn't answer. The API picks up where it stopped. */
  async function ask(message: string, again = false) {
    if (busyRef.current) return;
    busyRef.current = true;
    let unanswered = failed; // what a failure from here on leaves
    setBusy(true);
    setError("");
    setFailed(false);
    try {
      let id = sessionStorage.getItem(CHAT_KEY);
      if (!id) {
        const { data, error } = await browserApi.POST("/assistant/conversations");
        if (!data) return setError(refusal(error).message);
        id = data.id;
        sessionStorage.setItem(CHAT_KEY, id);
      }
      const { data, error } = await browserApi.POST("/assistant/conversations/{conversation_id}/messages", {
        params: { path: { conversation_id: id } },
        body: { text: message },
        parseAs: "stream",
      });
      if (!data) {
        setFailed(unanswered);
        return setError(refusal(error).message);
      }
      // A tapped network leaves what they were typing.
      if (textRef.current?.value.trim() === message) textRef.current.value = "";
      setChatId(id);
      unanswered = true;
      setMessages((all) => {
        const reply = all.at(-1);
        if (!again) return [...all, { role: "passenger", text: message }, { role: "assistant", text: "" }];
        // Writes over a reply that broke off, but keeps its cards.
        return reply?.role === "assistant" ? [...all.slice(0, -1), { ...reply, text: "" }] : [...all, { role: "assistant", text: "" }];
      });
      let complete = false;
      for await (const e of readEvents<Schemas["ChatEvent"]>(data)) {
        addToReply(e.text, e.items);
        if (e.draft) {
          complete = true;
          setFailed(e.failed);
          if (e.ready) setReport(e.draft);
        }
      }
      if (!complete) setFailed(true);
    } catch {
      setFailed(unanswered);
      setError("We couldn't reach the assistant. Try again, or use the form.");
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  /** Fills the box but doesn't send, so they can add details and a tap costs no model call. */
  function startWith(thing: string) {
    if (!textRef.current) return;
    textRef.current.value = `I lost my ${thing}`;
    textRef.current.focus();
  }

  // The chat is done with, so the next loss starts a new one.
  const onSent = useCallback(() => {
    sessionStorage.removeItem(CHAT_KEY);
    setSent(true);
  }, []);

  function startAgain() {
    sessionStorage.removeItem(CHAT_KEY);
    setMessages([]);
    setChatId("");
    setReport(null);
    setSent(false);
    setFailed(false);
    setError("");
  }

  const last = messages.at(-1);
  const pickNetwork = !busy && !failed && !report && last?.role === "assistant" && ASKS_NETWORK.test(last.text);
  const lastSaid = messages.filter((m) => m.role === "passenger").at(-1)?.text;

  return (
    // overflow-clip, because the scrollIntoView above can scroll an overflow-hidden box and cut off its header.
    <section
      aria-label="Chat with our assistant"
      data-started={messages.length > 0 || undefined}
      className={cn(
        "flex flex-col overflow-clip rounded-3xl bg-card shadow-lg ring-1 shadow-foreground/5 ring-foreground/10",
        // Once started, as tall as the screen allows, less the site's header and, on phones, its tab bar.
        messages.length > 0 ? "h-[calc(100dvh-11.5rem)] min-h-96 sm:h-[calc(100dvh-8rem)] lg:h-[calc(100dvh-11rem)] lg:max-h-[46rem]" : "lg:h-[30rem]",
      )}
    >
      <div className="flex items-center gap-3 border-b px-4 py-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-full bg-primary text-primary-foreground">
          <Bot aria-hidden className="size-5" />
        </span>
        <div>
          <p className="font-semibold">Lost and found assistant</p>
          <p className="text-sm text-muted-foreground">Automated. Can make mistakes.</p>
        </div>
        {messages.length > 0 && (
          <Button type="button" variant="ghost" disabled={busy} onClick={startAgain} className="ml-auto">
            New chat
          </Button>
        )}
      </div>

      {/* Focusable, so the keyboard can scroll it. relative keeps the sr-only labels inside, or they stretch the page. */}
      <ul ref={log} role="log" aria-label="Messages" aria-busy={busy} tabIndex={0} className="relative min-h-0 flex-1 space-y-3 overflow-y-auto bg-muted/50 p-4">
        <li>
          <span className="sr-only">Assistant: </span>
          <p className={ours}>Hi! I can check what&apos;s been handed in and write your lost report. What did you lose?</p>
        </li>
        {messages.length === 0 && (
          <li className="flex flex-wrap gap-2">
            {STARTERS.map((thing) => (
              <Button key={thing} type="button" variant="outline" onClick={() => startWith(thing)} className="rounded-full bg-card">
                {thing[0]?.toUpperCase() + thing.slice(1)}
              </Button>
            ))}
          </li>
        )}
        {messages.map((m, i) => (
          <li key={i}>
            <span className="sr-only">{m.role === "passenger" ? "You said: " : "Assistant: "}</span>
            {/* Cards first: the reply asks about them, and the last line is what's in view. */}
            {m.items && m.items.length > 0 && (
              <ul aria-label="Items handed in" className="mb-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-1">
                {m.items.map((item) => (
                  <ItemCard key={item.reference_code} item={item} />
                ))}
              </ul>
            )}
            {m.text.trim() ? (
              <p className={m.role === "passenger" ? theirs : ours}>{m.text.trim()}</p>
            ) : (
              busy &&
              i === messages.length - 1 && (
                <p className={cn(ours, "flex gap-1 py-4")}>
                  <span className="sr-only">Writing…</span>
                  {["", "[animation-delay:150ms]", "[animation-delay:300ms]"].map((delay) => (
                    <span key={delay} aria-hidden className={cn("size-2 animate-bounce rounded-full bg-muted-foreground motion-reduce:animate-none", delay)} />
                  ))}
                </p>
              )
            )}
          </li>
        ))}
        {pickNetwork && (
          <li>
            <ul aria-label="Networks" className="flex flex-wrap gap-2">
              {networks.map(([id, name]) => (
                <li key={id}>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => {
                      log.current?.focus({ preventScroll: true }); // the button is about to go
                      void ask(name);
                    }}
                    className="h-auto min-h-10 rounded-full bg-card px-4 text-left whitespace-normal"
                  >
                    {name}
                  </Button>
                </li>
              ))}
            </ul>
          </li>
        )}
        {report && (
          <li>
            <ReportCard key={chatId} draft={report} chatId={chatId} networks={networks} signedIn={signedIn} onSent={onSent} />
            {sent && (
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  log.current?.focus({ preventScroll: true }); // the button is about to go
                  startAgain();
                }}
                className="mt-3 h-10 rounded-full bg-card px-4"
              >
                Report another item
              </Button>
            )}
          </li>
        )}
      </ul>

      <div ref={end} className={cn("scroll-mb-24 border-t p-3 sm:scroll-mb-6 sm:p-4", sent && "hidden")}>
        {error && !failed && (
          <p role="alert" className="mb-3 rounded-lg bg-red-50 p-3 text-red-800">
            {error} {!chatId && <ReportLink text={() => textRef.current?.value ?? ""}>Open the form</ReportLink>}
          </p>
        )}

        {failed && lastSaid && (
          <div role="alert" className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg bg-amber-50 p-3 text-amber-950">
            <p className="flex-1 basis-56">{error || "The assistant can't answer right now. What you wrote is saved."}</p>
            <Button type="button" variant="outline" onClick={() => void ask(lastSaid, true)} className="bg-card">
              Try again
            </Button>
            {chatId && (
              <Link href={`/report?chat=${chatId}`} className="font-medium underline">
                Use the form
              </Link>
            )}
          </div>
        )}

        <form onSubmit={send} className="flex items-center gap-2">
          <input
            ref={textRef}
            aria-label="Your message"
            placeholder="Type a message"
            maxLength={1000}
            autoComplete="off"
            className="h-12 min-w-0 flex-1 rounded-full border border-input bg-background px-5 text-base outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
          />
          <Button disabled={busy} aria-label="Send" className="size-12 shrink-0 rounded-full">
            <SendHorizontal className="size-5" />
          </Button>
        </form>

      </div>
    </section>
  );
}
