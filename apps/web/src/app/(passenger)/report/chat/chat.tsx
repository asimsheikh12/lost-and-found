"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import { readEvents, type Schemas } from "@repo/api-client";
import { ItemCard } from "@/components/item-card";
import { ReportLink, SEARCH_TEXT_KEY } from "@/components/report-link";
import { button, input } from "@/components/sign-in-fields";
import { browserApi } from "@/lib/browser-api";
import { refusal } from "@/lib/refusal";

type Message = { role: "passenger" | "assistant"; text: string; items?: Schemas["ItemSummary"][] };

// Kept for this tab, so coming back from an item's page, or a reload, shows the same chat.
const CHAT_KEY = "report-chat";

export function Chat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [description, setDescription] = useState("");
  const [finished, setFinished] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const textRef = useRef<HTMLInputElement>(null);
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
        setDescription(data.draft.english_text ?? "");
        setFinished(data.finished);
      })
      .catch(() => setError("We couldn't load your chat. Reload the page to try again."));
  }, []);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" }); // braces: some browsers return a value here, and React would call it
  }, [messages]);

  /** Adds to the reply being written, which is always the last message. */
  function addToReply(more: string, items: Schemas["ItemSummary"][]) {
    setMessages((all) => {
      const reply = all.at(-1);
      if (reply?.role !== "assistant") return all;
      return [...all.slice(0, -1), { ...reply, text: reply.text + more, items: [...(reply.items ?? []), ...items] }];
    });
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    const message = textRef.current?.value.trim();
    if (!message || busy) return;
    setBusy(true);
    setError("");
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
      if (!data) return setError(refusal(error).message);
      if (textRef.current) textRef.current.value = "";
      setMessages((all) => [...all, { role: "passenger", text: message }, { role: "assistant", text: "" }]);
      let complete = false;
      for await (const e of readEvents<Schemas["ChatEvent"]>(data)) {
        addToReply(e.text, e.items);
        if (e.draft) {
          complete = true;
          setDescription(e.draft.english_text ?? "");
          setFinished(e.finished);
        }
      }
      if (!complete) setError("The reply was cut off. Send your message again, or use the form.");
    } catch {
      setError("We couldn't reach the assistant. Try again, or use the form.");
    } finally {
      setBusy(false);
    }
  }

  function startAgain() {
    sessionStorage.removeItem(CHAT_KEY);
    setMessages([]);
    setDescription("");
    setFinished(false);
  }

  const said = messages.filter((m) => m.role === "passenger").map((m) => m.text);
  const forForm = () => (description || [...said, textRef.current?.value].filter(Boolean).join(". ")).slice(0, 1000);

  return (
    <>
      <ul role="log" aria-label="Chat" aria-busy={busy} className="mt-6 space-y-4">
        {messages.map((m, i) => (
          <li key={i} className={m.role === "passenger" ? "ml-10" : "mr-10"}>
            <span className="sr-only">{m.role === "passenger" ? "You said: " : "Assistant: "}</span>
            {(m.text || (busy && i === messages.length - 1)) && (
              <p
                className={`rounded-lg p-3 break-words whitespace-pre-line ${
                  m.role === "passenger" ? "bg-neutral-200 dark:bg-neutral-800" : "border border-neutral-300 dark:border-neutral-700"
                }`}
              >
                {m.text.trim() || "Writing…"}
              </p>
            )}
            {m.items && m.items.length > 0 && (
              <ul aria-label="Items handed in" className="mt-2 space-y-2">
                {m.items.map((item) => (
                  <ItemCard key={item.reference_code} item={item} />
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
      <div ref={end} />

      {error && (
        <p role="alert" className="mt-4 rounded-lg bg-red-50 p-3 text-red-800 dark:bg-red-950 dark:text-red-300">
          {error}
        </p>
      )}

      {finished ? (
        <p role="status" className="mt-6">
          This chat is finished. Review your report and send it, or{" "}
          <button type="button" onClick={startAgain} className="underline">
            start a new chat
          </button>
          .
        </p>
      ) : (
        <form onSubmit={send} className="mt-6 space-y-3">
          <label className="block font-medium">
            {messages.length === 0 ? "What did you lose?" : "Your answer"}
            <input ref={textRef} required maxLength={1000} autoComplete="off" className={input} />
          </label>
          <button disabled={busy} className={button}>
            {busy ? "Wait for the reply…" : "Send"}
          </button>
        </form>
      )}

      <p className="mt-6">
        <ReportLink text={forForm}>{messages.length > 0 ? "Review and send" : "Use a form instead"}</ReportLink>
      </p>
    </>
  );
}
