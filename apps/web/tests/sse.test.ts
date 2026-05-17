import { describe, expect, it } from "vitest";

import { streamSSE } from "../lib/sse";

/** Build a Response whose body streams the given chunks of bytes. */
function streamingResponse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "content-type": "text/event-stream" },
  });
}

async function collect(generator: AsyncGenerator<{ event: string; data: string }>) {
  const out: { event: string; data: string }[] = [];
  for await (const item of generator) out.push(item);
  return out;
}

describe("streamSSE", () => {
  it("parses a single data-only event", async () => {
    globalThis.fetch = async () => streamingResponse(["data: hello\n\n"]);
    const events = await collect(streamSSE("http://x/sse"));
    expect(events).toEqual([{ event: "message", data: "hello" }]);
  });

  it("uses the most recent `event:` field for the next data event", async () => {
    globalThis.fetch = async () =>
      streamingResponse([
        "event: interrupt\n",
        'data: {"id":"x"}\n\n',
        "event: messages\n",
        'data: {"role":"assistant"}\n\n',
      ]);
    const events = await collect(streamSSE("http://x/sse"));
    expect(events).toEqual([
      { event: "interrupt", data: '{"id":"x"}' },
      { event: "messages", data: '{"role":"assistant"}' },
    ]);
  });

  it("resets event type to `message` between events", async () => {
    globalThis.fetch = async () =>
      streamingResponse(["event: foo\n", "data: A\n\n", "data: B\n\n"]);
    const events = await collect(streamSSE("http://x/sse"));
    expect(events).toEqual([
      { event: "foo", data: "A" },
      { event: "message", data: "B" },
    ]);
  });

  it("handles chunks split mid-line", async () => {
    globalThis.fetch = async () =>
      streamingResponse(["event: par", "tial\n", "data: he", "llo\n\n"]);
    const events = await collect(streamSSE("http://x/sse"));
    expect(events).toEqual([{ event: "partial", data: "hello" }]);
  });

  it("ignores `:` heartbeat lines", async () => {
    globalThis.fetch = async () => streamingResponse([": keepalive\n\n", "data: payload\n\n"]);
    const events = await collect(streamSSE("http://x/sse"));
    expect(events).toEqual([{ event: "message", data: "payload" }]);
  });

  it("throws on non-2xx status", async () => {
    globalThis.fetch = async () =>
      new Response("nope", { status: 500, headers: { "content-type": "text/plain" } });
    await expect(collect(streamSSE("http://x/sse"))).rejects.toThrow("500");
  });
});
