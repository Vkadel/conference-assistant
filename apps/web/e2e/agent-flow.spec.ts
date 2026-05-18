/**
 * Full single-shot agent run — Option B from the agent-coverage decision.
 *
 * Drives the orchestrator end-to-end:
 *   1. Create project + upload 2 fixture images via the API.
 *   2. POST /runs to kick off the agent.
 *   3. Open the SSE stream and parse events as they arrive.
 *   4. When the propose_themes interrupt fires, POST /resume accepting
 *      every proposed theme (no edits, no rejections).
 *   5. Keep reading until the stream closes (run reaches a terminal node).
 *   6. Verify the deck HTML was rendered to the VFS and that the
 *      image_analyses + themes tables filled in.
 *
 * Cost: ~$0.50 per run across vision + Sonnet + Opus + Haiku calls.
 * Wall-clock: typically 90-180s. Tagged `@agent` so the default
 * `pnpm --filter web test:e2e` excludes it; run via
 * `pnpm --filter web test:e2e:agent`.
 */
import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import { createRun, listImageAnalyses, uploadArtifact } from "../lib/api";
import {
  createTestProject,
  deleteTestProject,
  requireLanggraphUp,
  requireServicesUp,
  waitForArtifactCount,
} from "./helpers/api";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES = path.join(__dirname, "fixtures", "images");
const API_BASE = process.env.CONFITT_API_URL ?? "http://localhost:8000";

// Two images keeps cost ~$0.50/run and still exercises every sub-agent:
// extraction-agent (×2), external-search-agent, theme-discovery-agent,
// evidence-checker-agent, insight-synthesizer-agent, deck-composer-agent.
const FIXTURE_NAMES = ["02-bullet-slide.jpg", "03-chart-slide.jpg"];

interface SseEvent {
  event: string;
  data: string;
}

interface InterruptValue {
  // langgraph SDK has emitted both shapes; handle either.
  tool_call?: { name?: string; args?: { themes?: Array<{ claim: string }> } };
  action_requests?: Array<{ name?: string; args?: { themes?: Array<{ claim: string }> } }>;
}

interface InterruptEventPayload {
  interrupt_id: string;
  kind: string;
  payload: { interrupts: Array<{ value?: InterruptValue }> };
}

function extractProposedThemes(parsed: InterruptEventPayload): Array<{ claim: string }> {
  const value = parsed.payload?.interrupts?.[0]?.value;
  if (!value) return [];
  if (value.tool_call?.args?.themes) return value.tool_call.args.themes;
  const firstAction = value.action_requests?.[0];
  return firstAction?.args?.themes ?? [];
}

/**
 * Parse the API's SSE stream incrementally. Yields one SseEvent per
 * `event:`/`data:` block. Stream ends when the underlying body closes.
 */
/**
 * Stream SSE events from an HTTP request via node:http (NOT global fetch).
 *
 * Node's undici-based fetch buffers chunked responses in a way that
 * breaks long-lived SSE: chunks arrive only after the stream closes.
 * node:http exposes the raw IncomingMessage stream which surfaces
 * chunks as they come off the wire.
 *
 * Supports both GET (no body) and POST (with JSON body) — the resume
 * endpoint is POST and returns its own SSE stream.
 */
async function* readSse(
  url: string,
  options: { method?: "GET" | "POST"; body?: unknown } = {},
): AsyncIterable<SseEvent> {
  const http = await import("node:http");
  const parsed = new URL(url);
  const bodyStr = options.body !== undefined ? JSON.stringify(options.body) : undefined;
  const headers: Record<string, string> = { accept: "text/event-stream" };
  if (bodyStr !== undefined) {
    headers["content-type"] = "application/json";
    headers["content-length"] = String(Buffer.byteLength(bodyStr));
  }
  const req = http.request({
    hostname: parsed.hostname,
    port: parsed.port,
    path: parsed.pathname + parsed.search,
    method: options.method ?? "GET",
    headers,
  });
  if (bodyStr !== undefined) req.write(bodyStr);
  req.end();
  const res = await new Promise<import("node:http").IncomingMessage>((resolve, reject) => {
    req.on("response", resolve);
    req.on("error", reject);
  });
  if (res.statusCode !== 200) {
    throw new Error(`SSE ${url} returned ${res.statusCode}`);
  }
  res.setEncoding("utf8");
  let buffer = "";
  for await (const chunk of res as AsyncIterable<string>) {
    buffer += chunk;
    // sse-starlette uses CRLF; normalize so a single split pattern works.
    buffer = buffer.replace(/\r\n/g, "\n");
    let idx: number;
    while ((idx = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      let event = "message";
      const dataLines: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
      }
      if (dataLines.length > 0) yield { event, data: dataLines.join("\n") };
    }
  }
}

test.describe("@agent full single-shot run via langgraph", () => {
  // Opt-in: this test costs real money and takes 90-180s.
  test.skip(
    !process.env.RUN_E2E_AGENT,
    "Set RUN_E2E_AGENT=1 to run this spec (~$0.50, ~2 minutes per run).",
  );

  test.beforeAll(async () => {
    await requireServicesUp();
    await requireLanggraphUp();
  });

  test.setTimeout(540_000); // 9 min ceiling — typical resume tail can run ~5-7 min

  let projectId: string | null = null;

  test.afterEach(async () => {
    if (projectId) await deleteTestProject(projectId);
    projectId = null;
  });

  test("orchestrator: extraction → search → themes → deck", async () => {
    // 1. Project + 2 images via API.
    const project = await createTestProject("playwright-agent");
    projectId = project.id;

    for (const name of FIXTURE_NAMES) {
      const buffer = await (await import("node:fs/promises")).readFile(path.join(FIXTURES, name));
      const file = new File([buffer], name, { type: "image/jpeg" });
      await uploadArtifact(project.id, file, API_BASE);
    }
    await waitForArtifactCount(project.id, FIXTURE_NAMES.length);

    // 2. Kick off the run.
    const run = await createRun(project.id, API_BASE);

    // 3. Drain the initial events stream until the propose_themes interrupt.
    //    The stream closes server-side as soon as the agent pauses, so we
    //    just loop until the iterator ends or we see the interrupt event.
    let interruptId: string | null = null;
    const proposedClaims: string[] = [];
    const eventCounts: Record<string, number> = {};
    const eventsUrl = `${API_BASE}/api/projects/${project.id}/runs/${run.id}/events`;
    for await (const ev of readSse(eventsUrl)) {
      eventCounts[ev.event] = (eventCounts[ev.event] ?? 0) + 1;
      if (ev.event === "interrupt") {
        const parsed = JSON.parse(ev.data) as InterruptEventPayload;
        interruptId = parsed.interrupt_id;
        for (const t of extractProposedThemes(parsed)) proposedClaims.push(t.claim);
      }
      if (ev.event === "error") throw new Error(`agent stream errored: ${ev.data}`);
    }

    expect(interruptId, "expected a propose_themes interrupt to fire").not.toBeNull();
    expect(proposedClaims.length, "expected at least one proposed theme").toBeGreaterThan(0);

    // 4. Resume: accept all themes. The resume endpoint returns another
    //    SSE stream that drives the rest of the agent (evidence ->
    //    insight -> deck-compose -> html-build). We consume it but
    //    short-circuit as soon as the deck file appears at the
    //    UUID-keyed path the API serves it from — the agent's final
    //    text response takes another minute or two after the deck is
    //    written, which is wasted wall-clock for this assertion.
    const acceptedIndices = proposedClaims.map((_, i) => i);
    const resumeUrl = `${API_BASE}/api/projects/${project.id}/runs/${run.id}/resume`;
    const deckUrl = `${API_BASE}/api/projects/${project.id}/runs/${run.id}/deck`;
    const resumeEventCounts: Record<string, number> = {};
    let deckReady = false;
    const startedAt = Date.now();

    for await (const ev of readSse(resumeUrl, {
      method: "POST",
      body: {
        interrupt_id: interruptId,
        response: { accepted: acceptedIndices, rejected: [], edited: {} },
      },
    })) {
      resumeEventCounts[ev.event] = (resumeEventCounts[ev.event] ?? 0) + 1;
      if (ev.event === "error") throw new Error(`resume stream errored: ${ev.data}`);
      // Check the deck file every ~5s — cheap HEAD; bail out as soon as
      // it materializes so the test doesn't wait on the final reply.
      if ((Date.now() - startedAt) % 5000 < 200) {
        const headRes = await fetch(deckUrl, { method: "HEAD" }).catch(() => null);
        if (headRes?.ok) {
          deckReady = true;
          break;
        }
      }
    }
    console.log("initial-stream event counts:", eventCounts);
    console.log("resume-stream event counts:", resumeEventCounts);
    console.log("deck ready mid-stream:", deckReady);

    // 5. After the stream closes, verify the deck rendered. The
    // orchestrator writes to dev-user/<pid>/decks/<rid>.html via the
    // html-build skill; GET /deck either returns 200 with HTML or 404
    // if the run failed before reaching that step.
    const deckRes = await fetch(`${API_BASE}/api/projects/${project.id}/runs/${run.id}/deck`);
    expect(deckRes.ok, `GET /deck ${deckRes.status} — orchestrator never produced a deck`).toBe(
      true,
    );
    const html = await deckRes.text();
    expect(html, "deck HTML is empty").toMatch(/<html|<!DOCTYPE/i);

    // 6. image_analyses should contain entries for each fixture image.
    // The agent's analyze_image tool persists per-image as it goes.
    const analyses = await listImageAnalyses(project.id, API_BASE);
    expect(analyses.length, "expected one analysis per uploaded image").toBeGreaterThanOrEqual(
      FIXTURE_NAMES.length,
    );
    for (const a of analyses) {
      expect(a.raw_text.length, "analysis raw_text is empty").toBeGreaterThan(0);
      expect(a.layout.length, "analysis layout is empty").toBeGreaterThan(0);
    }
  });
});
