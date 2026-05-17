/** SSE consumer that works for both GET and POST endpoints.
 *
 * Browser `EventSource` is GET-only and lacks an init/headers/body API.
 * The native `fetch` + `ReadableStream` works for both and supports
 * cancellation via AbortSignal.
 */

export type SSEEvent = {
  event: string;
  data: string;
};

/** Yield server-sent events from a fetch response stream.
 *
 * Yields one {event, data} per `data:` line. Multi-line `data:` continuations
 * are joined per the SSE spec.
 *
 * Throws if the response is not 2xx.
 */
export async function* streamSSE(url: string, init?: RequestInit): AsyncGenerator<SSEEvent> {
  const response = await fetch(url, {
    ...init,
    headers: {
      Accept: "text/event-stream",
      ...(init?.headers ?? {}),
    },
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => "");
    throw new Error(`SSE ${response.status}: ${detail}`);
  }
  if (!response.body) {
    throw new Error("SSE response has no body");
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let currentEvent = "message";
  let dataLines: string[] = [];

  const flush = function* (): Generator<SSEEvent> {
    if (dataLines.length > 0) {
      yield { event: currentEvent, data: dataLines.join("\n") };
      dataLines = [];
      currentEvent = "message";
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      yield* flush();
      return;
    }
    buffer += value;

    // SSE spec: events are delimited by a blank line.
    while (true) {
      const newlineIdx = buffer.indexOf("\n");
      if (newlineIdx < 0) break;

      const line = buffer.slice(0, newlineIdx).replace(/\r$/, "");
      buffer = buffer.slice(newlineIdx + 1);

      if (line === "") {
        yield* flush();
        continue;
      }
      if (line.startsWith(":")) {
        // Comment / heartbeat — ignore.
        continue;
      }
      if (line.startsWith("event:")) {
        currentEvent = line.slice("event:".length).trim();
        continue;
      }
      if (line.startsWith("data:")) {
        const data = line.slice("data:".length).replace(/^\s/, "");
        dataLines.push(data);
        continue;
      }
      // Unknown field — ignore per spec.
    }
  }
}
