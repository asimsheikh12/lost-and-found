import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

type Options = Omit<NonNullable<Parameters<typeof createClient>[0]>, "baseUrl">;

/** Typed REST client generated from the FastAPI OpenAPI schema. */
export function createApiClient(baseUrl: string, options: Options = {}) {
  return createClient<paths>({ baseUrl, ...options });
}

/** The JSON events of a streamed reply (`parseAs: "stream"`), each as soon as it arrives. */
export async function* readEvents<T>(stream: ReadableStream<Uint8Array>): AsyncGenerator<T> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    // A network chunk can end in the middle of an event, or of a letter.
    buffer += decoder.decode(value, { stream: true });
    const events = buffer.split("\n\n");
    buffer = events.pop() ?? "";
    for (const event of events) {
      if (event.startsWith("data: ")) yield JSON.parse(event.slice(6)) as T; // the rest are pings
    }
  }
}
