/** SSE consumer that works for both GET and POST endpoints.
 *
 * Browser `EventSource` is GET-only and lacks an init/headers/body API.
 * The native `fetch` + `ReadableStream` works for both and supports
 * cancellation via AbortSignal.
 *
 * Idle-timeout: if no event (real OR keepalive) arrives for `idleTimeoutMs`,
 * the generator throws an `SSEStallError`. The backend emits a `keepalive`
 * event every ~8s, so a 30s idle timeout flags any genuine connection drop
 * while tolerating normal sub-agent dispatch gaps.
 */

export type SSEEvent = {
  event: string;
  data: string;
};

export class SSEStallError extends Error {
  constructor(idleMs: number) {
    super(
      `SSE went silent for ${Math.round(idleMs / 1000)}s — assuming the connection dropped. ` +
        "The agent is likely still running server-side; reload to resume from the persisted transcript.",
    );
    this.name = "SSEStallError";
  }
}

const _DEFAULT_IDLE_TIMEOUT_MS = 30_000;

/** Yield server-sent events from a fetch response stream.
 *
 * Yields one {event, data} per `data:` line. Multi-line `data:` continuations
 * are joined per the SSE spec.
 *
 * Throws `SSEStallError` if no event arrives for `idleTimeoutMs`.
 * Throws on non-2xx response.
 */
export async function* streamSSE(
  url: string,
  init?: RequestInit & { idleTimeoutMs?: number },
): AsyncGenerator<SSEEvent> {
  const { idleTimeoutMs: idleTimeoutMsOpt, ...fetchInit } = init ?? {};
  const idleTimeoutMs = idleTimeoutMsOpt ?? _DEFAULT_IDLE_TIMEOUT_MS;
  const controller = new AbortController();
  // Preserve the caller's signal if they passed one; otherwise we own it.
  if (fetchInit.signal) {
    fetchInit.signal.addEventListener("abort", () => controller.abort(), { once: true });
  }

  const response = await fetch(url, {
    ...fetchInit,
    signal: controller.signal,
    headers: {
      Accept: "text/event-stream",
      ...(fetchInit.headers ?? {}),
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

  // Race each reader.read() against an idle-timeout timer. A keepalive
  // event from the server resets the timer just like a real event would —
  // both look like activity from the SSE parser's point of view.
  try {
    while (true) {
      let timer: ReturnType<typeof setTimeout> | null = null;
      const idlePromise = new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new SSEStallError(idleTimeoutMs)), idleTimeoutMs);
      });
      let chunk: ReadableStreamReadResult<string>;
      try {
        chunk = await Promise.race([reader.read(), idlePromise]);
      } finally {
        if (timer) clearTimeout(timer);
      }
      const { done, value } = chunk;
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
  } catch (err) {
    // Abort the underlying fetch so we don't leak a connection.
    controller.abort();
    throw err;
  }
}
