"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import {
  cancelRun,
  createRun,
  getRun,
  getTrajectory,
  listArtifacts,
  listImageAnalyses,
  resumeRunAsync,
  runChatMessageUrl,
  runDeckUrl,
  runEventsUrl,
  runResumeUrl,
  sendChatMessageAsync,
  startRunAsync,
  type ThemeCandidate,
  type TrajectoryEvent,
} from "../lib/api";
import { streamSSE, type SSEEvent } from "../lib/sse";

import { InterruptCard } from "./interrupt-card";

// Transport flag. Toggle via `NEXT_PUBLIC_USE_REST_POLLING=1` in apps/web/.env.local.
// When true: chat uses REST endpoints + trajectory polling (robust to drops).
// When false (default): legacy SSE streaming.
const USE_REST_POLLING = process.env.NEXT_PUBLIC_USE_REST_POLLING === "1";

// Adaptive poll interval: tight while the agent is working, slack when idle.
const POLL_INTERVAL_RUNNING_MS = 300;
const POLL_INTERVAL_IDLE_MS = 2000;

/**
 * Left-pane chat for the run page.
 *
 * Two phases:
 *
 *   - LOCKED — ETL is still running on the agent side. We don't open the
 *     SSE yet, because the only events we'd receive are middleware-internal
 *     progress pings, which are better visualized by the right-pane photo
 *     carousel. Instead we render a single "we're working" card with a
 *     prominent bookmark URL so the user can close the tab and come back.
 *
 *   - OPEN — every photo has an analysis row. We open the SSE GET /events
 *     to pick up the orchestrator's greeting and subsequent agent turns,
 *     and enable the chat input.
 *
 * The transition is detected by polling `image_analyses` vs `artifacts`.
 *
 * `onAgentTurnComplete` fires every time status flips back to idle after a
 * streaming/resuming turn — the parent uses it to refresh the slide grid
 * so any newly written slides show up immediately.
 */
type RunStatus = "locked" | "streaming" | "awaiting-interrupt" | "idle" | "error";

type PendingInterrupt = {
  interruptId: string;
  themes: ThemeCandidate[];
};

type ChatBubble =
  | { id: string; role: "user" | "assistant"; text: string }
  | { id: string; role: "tool"; toolName: string | null; text: string; links: ToolLink[] };

type ToolLink = {
  url: string;
  title: string | null;
};

type TodoStatus = "pending" | "in_progress" | "completed";
type TodoItem = { content: string; status: TodoStatus };

/** Parse a deepagents write_todos tool result body.
 *
 * The TodoListMiddleware emits results shaped like:
 *   "Updated todo list to [{'content': '...', 'status': 'pending'}, ...]"
 *
 * The list is a Python repr (single-quoted), not JSON. We coerce it to
 * JSON-safe form before parsing. Returns null on any parse failure so the
 * caller can fall back to the raw text card.
 */
function parseTodos(body: string): TodoItem[] | null {
  const start = body.indexOf("[");
  const end = body.lastIndexOf("]");
  if (start === -1 || end === -1 || end <= start) return null;
  const repr = body.slice(start, end + 1);
  // Python repr → JSON: swap single quotes to double, but only for keys/strings
  // that don't already contain double quotes. Simple two-pass swap is safe here
  // because the values come from a controlled tool, not arbitrary user input.
  const jsonish = repr
    .replace(/'/g, '"')
    .replace(/\bTrue\b/g, "true")
    .replace(/\bFalse\b/g, "false")
    .replace(/\bNone\b/g, "null");
  let parsed: unknown;
  try {
    parsed = JSON.parse(jsonish);
  } catch {
    return null;
  }
  if (!Array.isArray(parsed)) return null;
  const out: TodoItem[] = [];
  for (const item of parsed) {
    if (!item || typeof item !== "object") continue;
    const obj = item as Record<string, unknown>;
    const content = typeof obj.content === "string" ? obj.content : null;
    const status = typeof obj.status === "string" ? obj.status : null;
    if (!content || !status) continue;
    const normalized: TodoStatus =
      status === "in_progress" || status === "completed" ? status : "pending";
    out.push({ content, status: normalized });
  }
  return out.length > 0 ? out : null;
}

type RawEvent = {
  seq: number;
  event: string;
  data: string;
};

const ETL_POLL_MS = 3000;
const _DECK_LINE_RE = /Deck:\s+([^\s]+\/decks\/[^\s]+\.html)/;

function _findDeckPath(rawEvents: RawEvent[]): string | null {
  for (let i = rawEvents.length - 1; i >= 0; i--) {
    const row = rawEvents[i];
    if (!row) continue;
    const match = row.data.match(_DECK_LINE_RE);
    if (match && match[1]) return match[1];
  }
  return null;
}

/** Pull a renderable chat entry out of a parsed `messages` SSE payload.
 *
 * The langgraph SDK's `stream_mode=messages` emits a variety of shapes —
 * a `BaseMessage` dict, a `(chunk, metadata)` tuple, or a list of those.
 * We try the common ones and return null when nothing renders as chat.
 *
 * Tool messages (`type === "tool"`) become their own bubble kind so the
 * chat can show extracted links instead of dumping the raw JSON the tool
 * returned. Assistant chunks with empty content (a pure tool-call) are
 * skipped — they show up in the raw debug log only.
 */
function extractMessage(data: unknown): ChatBubble | null {
  const candidate = unwrapMessage(data);
  if (!candidate) return null;
  const obj = candidate as Record<string, unknown>;
  const type = obj.type ?? obj.role;
  const text = coerceContent(obj.content);

  if (type === "tool") {
    if (!text) return null;
    const toolName =
      typeof obj.name === "string" && obj.name
        ? obj.name
        : typeof obj.tool === "string"
          ? obj.tool
          : null;
    const id =
      typeof obj.id === "string" && obj.id
        ? obj.id
        : typeof obj.tool_call_id === "string" && obj.tool_call_id
          ? `tool-${obj.tool_call_id}`
          : `tool-${Math.random()}`;
    return { id, role: "tool", toolName, text, links: extractLinks(text) };
  }

  if (!text) return null;
  const role: "user" | "assistant" = type === "human" || type === "user" ? "user" : "assistant";
  const id = typeof obj.id === "string" && obj.id ? obj.id : `${role}-${Math.random()}`;
  return { id, role, text };
}

const _URL_RE = /https?:\/\/[^\s"'<>`)\]}]+/g;

/** Extract URLs from a tool-result body, de-duplicated.
 *
 * If the body parses as JSON, also pull `title`/`name` adjacent to each URL
 * for nicer link text. Falls back to regex over the raw text for everything
 * else (truncated JSON, plaintext, etc.).
 */
function extractLinks(text: string): ToolLink[] {
  const titled = extractTitledLinksFromJson(text);
  if (titled.length > 0) return titled;
  const seen = new Set<string>();
  const out: ToolLink[] = [];
  for (const match of text.matchAll(_URL_RE)) {
    const url = match[0].replace(/[.,;:!?]+$/, "");
    if (seen.has(url)) continue;
    seen.add(url);
    out.push({ url, title: null });
  }
  return out;
}

function extractTitledLinksFromJson(text: string): ToolLink[] {
  let root: unknown;
  try {
    root = JSON.parse(text);
  } catch {
    return [];
  }
  const seen = new Set<string>();
  const out: ToolLink[] = [];
  const walk = (node: unknown): void => {
    if (Array.isArray(node)) {
      for (const item of node) walk(item);
      return;
    }
    if (node && typeof node === "object") {
      const rec = node as Record<string, unknown>;
      const urlVal = rec.url ?? rec.link ?? rec.href;
      if (typeof urlVal === "string" && /^https?:\/\//.test(urlVal) && !seen.has(urlVal)) {
        seen.add(urlVal);
        const title =
          (typeof rec.title === "string" && rec.title) ||
          (typeof rec.name === "string" && rec.name) ||
          null;
        out.push({ url: urlVal, title });
      }
      for (const v of Object.values(rec)) walk(v);
    }
  };
  walk(root);
  return out;
}

function unwrapMessage(data: unknown): unknown | null {
  if (data == null) return null;
  // `(chunk, metadata)` tuple → serialized as a 2-element list.
  if (Array.isArray(data) && data.length > 0 && typeof data[0] === "object") {
    return data[0];
  }
  // Plain message dict.
  if (typeof data === "object") return data;
  return null;
}

function coerceContent(content: unknown): string | null {
  if (typeof content === "string") return content.length > 0 ? content : null;
  if (Array.isArray(content)) {
    const parts: string[] = [];
    for (const part of content) {
      if (typeof part === "string") {
        parts.push(part);
      } else if (part && typeof part === "object") {
        const p = part as Record<string, unknown>;
        if (typeof p.text === "string") parts.push(p.text);
      }
    }
    const joined = parts.join("");
    return joined.length > 0 ? joined : null;
  }
  return null;
}

function safeParseUrl(url: string): URL | null {
  try {
    return new URL(url);
  } catch {
    return null;
  }
}

type ParsedError = {
  message: string;
  kind: string | null;
  transient: boolean;
  // `category` is a higher-level classification used by the UI to pick
  // a tailored banner. `quota` covers both "ran out of credit" and
  // "exceeded per-day limit" — they look the same to the user
  // (top up / check billing) and aren't worth distinguishing in chrome.
  category: "quota" | "auth" | "transient" | null;
};

/** Pull a human-readable message out of an SSE `error` event payload.
 *
 * The backend sometimes emits its own `{"detail": "..."}` shape and
 * sometimes proxies the raw langgraph SDK error envelope, which looks
 * like `{"event": "error", "data": {"error": "...", "message": "..."}}`.
 * We try both, then fall back to the raw text so nothing is hidden.
 */
function parseErrorEvent(data: string): ParsedError {
  let parsed: unknown;
  try {
    parsed = JSON.parse(data);
  } catch {
    return { message: data, kind: null, transient: false, category: null };
  }

  const visit = (node: unknown): { message?: string; kind?: string } => {
    if (typeof node === "string") return { message: node };
    if (!node || typeof node !== "object") return {};
    const obj = node as Record<string, unknown>;
    const kind =
      (typeof obj.error === "string" && obj.error) ||
      (typeof obj.type === "string" && obj.type) ||
      undefined;
    const message =
      (typeof obj.message === "string" && obj.message) ||
      (typeof obj.detail === "string" && obj.detail) ||
      undefined;
    if (message || kind) return { message, kind };
    // recurse one level into common nests
    if (obj.data) return { kind, ...visit(obj.data) };
    return {};
  };

  const { message, kind } = visit(parsed);
  const kindLabel = kind ?? null;
  const haystack = `${kindLabel ?? ""} ${message ?? ""} ${data}`;
  // Quota: explicit billing-class signals from either provider.
  // Anthropic returns 400 with "credit balance is too low" / "billing";
  // OpenAI returns 429 with type "insufficient_quota" or message
  // mentioning "current quota" / "billing". We treat RateLimitError as
  // quota when the message body confirms it (langgraph dev sanitizes
  // most error bodies to "An internal error occurred" — in that case
  // we can't tell apart "throttled" from "out of money" from a single
  // event, so we fall back to the transient label and let the user
  // decide).
  const category: ParsedError["category"] =
    /insufficient_quota|credit.?balance|low.?balance|exceeded.your.current.quota|billing.detail|invoice|payment.?required|402/i.test(
      haystack,
    )
      ? "quota"
      : /authentication|unauthorized|invalid.api.key|api.?key.*(revoked|invalid)|401/i.test(
            haystack,
          )
        ? "auth"
        : /rate.?limit|timeout|overloaded|temporar|503|429|connection/i.test(haystack)
          ? "transient"
          : null;
  return {
    message: message ?? data,
    kind: kindLabel,
    transient: category === "transient" || category === "quota",
    category,
  };
}

function friendlyErrorTitle(parsed: ParsedError): string {
  if (parsed.category === "quota") return "LLM quota or credit exhausted";
  if (parsed.category === "auth") return "LLM API key rejected";
  if (!parsed.kind) return "Agent error";
  if (/rate.?limit/i.test(parsed.kind)) return "LLM rate limit hit";
  if (/timeout/i.test(parsed.kind)) return "Request timed out";
  if (/overloaded/i.test(parsed.kind)) return "Model overloaded";
  return parsed.kind;
}

/** Render the in-memory bubble stream + final agent plan as Markdown.
 *
 * Output is human-readable enough to paste into a doc and structured
 * enough to parse later. User messages are `> ...` blockquotes;
 * assistant messages stay as-is (the agent already speaks markdown);
 * tool results compress to a single line by default with the raw output
 * tucked under a `<details>` block so the file stays readable.
 */
function bubblesToMarkdown(bubbles: ChatBubble[], todos: TodoItem[], runId: string): string {
  const lines: string[] = [];
  lines.push(`# Confitt chat transcript`);
  lines.push("");
  lines.push(`Run ID: \`${runId}\``);
  lines.push(`Exported: ${new Date().toISOString()}`);
  lines.push("");

  if (todos.length > 0) {
    lines.push("## Agent plan");
    lines.push("");
    for (const t of todos) {
      const mark = t.status === "completed" ? "[x]" : t.status === "in_progress" ? "[~]" : "[ ]";
      lines.push(`- ${mark} ${t.content}`);
    }
    lines.push("");
  }

  lines.push("## Conversation");
  lines.push("");
  for (const b of bubbles) {
    if (b.role === "user") {
      lines.push("### You");
      lines.push("");
      for (const para of b.text.split("\n")) {
        lines.push(`> ${para}`);
      }
      lines.push("");
    } else if (b.role === "assistant") {
      lines.push("### Agent");
      lines.push("");
      lines.push(b.text);
      lines.push("");
    } else if (b.role === "tool") {
      // tool result — compact summary + raw payload collapsed
      const label = b.toolName ?? "tool";
      lines.push(`### Tool: \`${label}\``);
      lines.push("");
      if (b.links.length > 0) {
        for (const lnk of b.links) {
          const title = lnk.title ?? lnk.url;
          lines.push(`- [${title}](${lnk.url})`);
        }
        lines.push("");
      }
      lines.push("<details><summary>Raw output</summary>");
      lines.push("");
      lines.push("```");
      lines.push(b.text);
      lines.push("```");
      lines.push("");
      lines.push("</details>");
      lines.push("");
    }
  }

  return lines.join("\n");
}

function isMessageEvent(eventName: string): boolean {
  return eventName === "messages" || eventName.startsWith("messages/");
}

export function ChatPane({
  projectId,
  runId,
  onAgentTurnComplete,
}: {
  projectId: string;
  runId: string;
  onAgentTurnComplete?: () => void;
}) {
  const router = useRouter();
  const [etl, setEtl] = useState<{ total: number; done: number; complete: boolean }>({
    total: 0,
    done: 0,
    complete: false,
  });
  const [status, setStatus] = useState<RunStatus>("locked");
  const [bubbles, setBubbles] = useState<ChatBubble[]>([]);
  const [rawEvents, setRawEvents] = useState<RawEvent[]>([]);
  const [pending, setPending] = useState<PendingInterrupt | null>(null);
  const [resettingChat, setResettingChat] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  // Latest write_todos snapshot. The deepagents TodoListMiddleware emits a
  // fresh snapshot every time the agent calls write_todos; we keep only the
  // most recent one as the agent's live plan.
  const [todos, setTodos] = useState<TodoItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [compacting, setCompacting] = useState<boolean>(false);
  const [input, setInput] = useState("");
  const [showDebug, setShowDebug] = useState(false);
  const seqRef = useRef(0);
  const startedRef = useRef(false);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  // Stable callback ref so we can fire after streams resolve without
  // re-creating the SSE consumer on every render.
  const onAgentTurnCompleteRef = useRef(onAgentTurnComplete);
  useEffect(() => {
    onAgentTurnCompleteRef.current = onAgentTurnComplete;
  }, [onAgentTurnComplete]);

  // Poll ETL status until complete, then stop. A photo counts as "settled"
  // when either its analysis row exists OR the backend marked it as
  // analyze_failed_at (retries exhausted). Otherwise the chat sits at 99%
  // forever when any single photo can't be analyzed.
  const refreshEtl = useCallback(async () => {
    try {
      const [arts, anns] = await Promise.all([
        listArtifacts(projectId),
        listImageAnalyses(projectId),
      ]);
      const photos = arts.filter((a) => a.kind === "photo");
      const analyzedIds = new Set(anns.map((a) => a.artifact_id));
      const failedCount = photos.filter((p) => {
        const src = p.source_jsonb;
        return (
          src && typeof src === "object" && "analyze_failed_at" in src && src.analyze_failed_at
        );
      }).length;
      const done = analyzedIds.size;
      const settled = done + failedCount;
      const total = photos.length;
      const complete = total > 0 && settled >= total;
      setEtl({ total, done, complete });
    } catch {
      // Non-fatal; just stay locked one more tick.
    }
  }, [projectId]);

  useEffect(() => {
    refreshEtl();
  }, [refreshEtl]);

  useEffect(() => {
    if (etl.complete) return;
    const id = setInterval(refreshEtl, ETL_POLL_MS);
    return () => clearInterval(id);
  }, [etl.complete, refreshEtl]);

  function appendRaw(event: string, data: string) {
    const seq = seqRef.current++;
    setRawEvents((prev) => [...prev, { seq, event, data }]);
  }

  function appendUserBubble(text: string) {
    setBubbles((prev) => [...prev, { id: `user-${seqRef.current++}`, role: "user", text }]);
  }

  function upsertBubble(msg: ChatBubble) {
    setBubbles((prev) => {
      const idx = prev.findIndex((b) => b.id === msg.id);
      if (idx === -1) return [...prev, msg];
      // Streaming chunk for an existing message → replace with the latest
      // (langgraph emits cumulative content per chunk, not deltas to append).
      const next = prev.slice();
      next[idx] = msg;
      return next;
    });
  }

  // Returns true if the caller should stop consuming (interrupt or error).
  // `mode === "replay"` rebuilds bubbles from persisted transcript rows;
  // `mode === "live"` skips user-message echoes (the input handler already
  // appended them locally).
  function handleEvent(eventName: string, dataStr: string, mode: "live" | "replay"): boolean {
    // Keepalives are connection padding (backend emits every ~8s during
    // idle stretches so intermediaries don't sever the SSE). They're not
    // events — don't record, don't render.
    if (eventName === "keepalive") return false;

    appendRaw(eventName, dataStr);

    if (eventName === "interrupt") {
      try {
        const parsed = JSON.parse(dataStr) as {
          interrupt_id: string;
          kind: string;
          payload: {
            interrupts?: Array<{
              value?: { tool_call?: { args?: { themes?: ThemeCandidate[] } } };
            }>;
          };
        };
        const themes = extractThemes(parsed.payload);
        setPending({ interruptId: parsed.interrupt_id, themes });
        setStatus("awaiting-interrupt");
        return true;
      } catch (err) {
        setError(`Bad interrupt payload: ${err instanceof Error ? err.message : String(err)}`);
      }
      return false;
    }

    if (eventName === "error") {
      setStatus("error");
      setError(dataStr);
      return true;
    }

    if (eventName === "custom") {
      // Proactive-summarization middleware emits `kind: "compacting"`
      // at the start of compaction and `"compacted"` (or
      // `"compacting_failed"`) when it finishes, so the chat can show
      // a "Compacting…" badge for the few-second window it takes the
      // summarizer LLM to run.
      try {
        const parsed = JSON.parse(dataStr) as { data?: unknown } | unknown;
        const inner =
          parsed && typeof parsed === "object" && "data" in (parsed as object)
            ? (parsed as { data?: unknown }).data
            : parsed;
        const kind = (inner as { kind?: string } | null)?.kind;
        if (kind === "compacting") setCompacting(true);
        else if (kind === "compacted" || kind === "compacting_failed") setCompacting(false);
      } catch {
        // Non-fatal — debug log already has the raw event.
      }
      return false;
    }

    if (isMessageEvent(eventName)) {
      try {
        const parsed = JSON.parse(dataStr) as { data?: unknown } | unknown;
        // The SSE wrapper json-encodes a `{event, data, id}` envelope; the
        // message itself lives under `data`. Fall back to the parsed payload
        // for older shapes.
        const inner =
          parsed && typeof parsed === "object" && "data" in (parsed as object)
            ? (parsed as { data?: unknown }).data
            : parsed;
        const msg = extractMessage(inner);
        if (msg) {
          // Intercept write_todos tool results → update the live plan instead
          // of stuffing yet another tool-result card into the chat. We still
          // record the raw event in the debug log via appendRaw above.
          if (msg.role === "tool" && msg.toolName === "write_todos") {
            const parsedTodos = parseTodos(msg.text);
            if (parsedTodos) setTodos(parsedTodos);
          } else if (mode === "replay" || msg.role !== "user") {
            upsertBubble(msg);
          }
        }
      } catch {
        // Ignore unparseable message payloads — they still appear in the
        // debug log.
      }
    }
    return false;
  }

  async function consume(generator: AsyncGenerator<SSEEvent>) {
    for await (const evt of generator) {
      const stop = handleEvent(evt.event, evt.data, "live");
      if (stop) return;
    }
    setStatus("idle");
    onAgentTurnCompleteRef.current?.();
  }

  // Convert one persisted transcript row into the (event, data) tuple shape
  // handleEvent expects. SSE used to be the source of this shape; both the
  // mount-time replay AND the live poll loop go through this so the parsing
  // logic stays identical.
  function rowToSse(row: TrajectoryEvent): { event: string; data: string } {
    const payload = row.payload_jsonb;
    const eventName =
      (typeof payload.event === "string" && payload.event) ||
      (typeof payload.type === "string" && payload.type) ||
      "message";
    // For interrupt rows, the inner shape `{interrupt_id, kind, payload}`
    // lives under payload.data — that's what handleEvent's interrupt branch
    // parses. For everything else, pass the full payload JSON; handleEvent
    // unwraps `.data` itself for message events.
    const dataStr =
      eventName === "interrupt" && payload.data
        ? JSON.stringify(payload.data)
        : JSON.stringify(payload);
    return { event: eventName, data: dataStr };
  }

  // Replay persisted transcript rows on mount; status stays idle afterwards.
  function replayTrajectory(rows: TrajectoryEvent[]) {
    for (const row of rows) {
      const { event: eventName, data: dataStr } = rowToSse(row);
      // We don't want the replay to flip status into "awaiting-interrupt"
      // for already-resolved interrupts — pending interrupts get rehydrated
      // separately. For now, just skip the marker event; the underlying
      // message events still rebuild bubbles.
      if (eventName === "interrupt") continue;
      handleEvent(eventName, dataStr, "replay");
    }
  }

  // ─── REST polling loop ─────────────────────────────────────────────────
  //
  // While the agent is running on the server, we poll the trajectory
  // endpoint with `?since={lastSeq}` to pick up new events incrementally.
  // The poll cadence speeds up while events flow and slows down when idle.
  //
  // Returns when `run.status` flips out of `running`/`pending`, or when an
  // interrupt fires (we hand off to the InterruptCard and the user's
  // resume action will spin a new poll loop).

  const sinceSeqRef = useRef<number>(-1);
  const pollAbortRef = useRef<{ aborted: boolean }>({ aborted: false });

  async function pollLoop(): Promise<void> {
    pollAbortRef.current = { aborted: false };
    const myAbort = pollAbortRef.current;
    let backoff = POLL_INTERVAL_RUNNING_MS;
    while (!myAbort.aborted) {
      try {
        const since = sinceSeqRef.current;
        const rows = await getTrajectory(runId, since >= 0 ? { since } : {});
        if (rows.length > 0) {
          for (const row of rows) {
            const { event: eventName, data: dataStr } = rowToSse(row);
            // Use "live" mode so new interrupts trigger the InterruptCard,
            // and so user-message echoes are skipped (we appended them
            // locally in onSendMessage).
            const stop = handleEvent(eventName, dataStr, "live");
            sinceSeqRef.current = Math.max(sinceSeqRef.current, row.seq);
            if (stop) {
              return; // interrupt or error → caller decides what's next
            }
          }
          backoff = POLL_INTERVAL_RUNNING_MS;
        } else {
          // No new rows → check whether the run actually finished. If so,
          // exit the loop cleanly; if it's still running, keep polling.
          const run = await getRun(projectId, runId);
          if (run.status !== "running" && run.status !== "pending") {
            setStatus("idle");
            onAgentTurnCompleteRef.current?.();
            return;
          }
          backoff = POLL_INTERVAL_IDLE_MS;
        }
      } catch (err) {
        // Transient network error → back off and try again. Hard errors
        // (4xx) will surface to the user through their resulting empty
        // trajectory plus the run-status check above.
        backoff = POLL_INTERVAL_IDLE_MS;
        // eslint-disable-next-line no-console
        console.warn("poll loop:", err);
      }
      await new Promise((r) => setTimeout(r, backoff));
    }
  }

  function stopPolling() {
    pollAbortRef.current.aborted = true;
  }

  // Mount flow:
  //   - Fetch existing transcript first. If non-empty, this run has already
  //     been kicked off; replay the events to rebuild bubbles and STAY
  //     IDLE — opening /events again would re-trigger the initial user
  //     message and start a new turn against the same artifacts.
  //   - If transcript is empty, this is a fresh run: open SSE, which is
  //     what actually starts the agent (the GET is the trigger).
  //
  // Either way, opening the SSE is what creates the background LangGraph
  // run on the API side, which is what triggers the ETL middleware. If we
  // gated on etl.complete we'd deadlock: ETL waits for the SSE; the SSE
  // waits for ETL.
  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;
    (async () => {
      let existing: TrajectoryEvent[] = [];
      try {
        existing = await getTrajectory(runId);
      } catch {
        // Trajectory fetch is best-effort — fall through to live stream.
      }
      if (existing.length > 0) {
        replayTrajectory(existing);
        // Track the highest seq so a follow-up poll picks up only deltas.
        sinceSeqRef.current = Math.max(...existing.map((r) => r.seq), sinceSeqRef.current);
        // If the run is mid-stream and we're in REST mode, keep polling.
        if (USE_REST_POLLING) {
          try {
            const run = await getRun(projectId, runId);
            if (run.status === "running" || run.status === "pending") {
              setStatus("streaming");
              await pollLoop();
              return;
            }
          } catch {
            // Best-effort; fall through to idle.
          }
        }
        setStatus("idle");
        return;
      }
      setStatus("streaming");
      try {
        if (USE_REST_POLLING) {
          await startRunAsync(projectId, runId);
          await pollLoop();
        } else {
          await consume(streamSSE(runEventsUrl(projectId, runId)));
        }
      } catch (err) {
        setStatus("error");
        setError(err instanceof Error ? err.message : String(err));
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Stop polling on unmount so the next mount doesn't double-poll.
  useEffect(() => {
    return () => stopPolling();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Auto-scroll the chat log on new bubbles or new raw events (debug).
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [bubbles.length, rawEvents.length, showDebug]);

  async function onSubmitDecisions(response: {
    accepted: number[];
    rejected: number[];
    edited: Record<string, string>;
  }) {
    if (!pending) return;
    const interruptId = pending.interruptId;
    setPending(null);
    setStatus("streaming");
    try {
      if (USE_REST_POLLING) {
        await resumeRunAsync(projectId, runId, {
          interrupt_id: interruptId,
          response,
        });
        await pollLoop();
      } else {
        await consume(
          streamSSE(runResumeUrl(projectId, runId), {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ interrupt_id: interruptId, response }),
          }),
        );
      }
    } catch (err) {
      setStatus("error");
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function onSendMessage() {
    const text = input.trim();
    if (!text) return;
    if (status !== "idle") return;
    appendUserBubble(text);
    appendRaw("user", JSON.stringify({ content: text }));
    setInput("");
    setStatus("streaming");
    try {
      if (USE_REST_POLLING) {
        await sendChatMessageAsync(projectId, runId, text);
        await pollLoop();
      } else {
        await consume(
          streamSSE(runChatMessageUrl(projectId, runId), {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ content: text }),
          }),
        );
      }
    } catch (err) {
      setStatus("error");
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  if (status === "locked" || !etl.complete) {
    return <LockedPane projectId={projectId} runId={runId} etl={etl} />;
  }

  const deckPath = _findDeckPath(rawEvents);
  const canChat = status === "idle";

  const isWorking = status === "streaming" || status === "awaiting-interrupt";

  function downloadChat() {
    const md = bubblesToMarkdown(bubbles, todos, runId);
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `chat-${runId.slice(0, 8)}.md`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function cancelTurn() {
    // No confirm dialog — the cancel is itself the course-correction;
    // making the user click "yes I really want to stop the agent" twice
    // is just friction. The backend soft-cancel (action=interrupt) lets
    // any in-flight tool call finish so state stays consistent.
    setCancelling(true);
    try {
      await cancelRun(projectId, runId);
      stopPolling();
      setStatus("idle");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setCancelling(false);
    }
  }

  async function resetChat() {
    // Confirm because state-mutating chat work (delete_slide, etc.) might be
    // in flight; users would lose visibility into it. Photos, analyses, and
    // built slides survive because they're project-scoped — only the
    // conversation thread is fresh.
    if (
      !window.confirm(
        "Start a fresh chat?\n\n" +
          "Your photos, analyses, and slides stay — only the conversation history " +
          "resets so the model isn't carrying any prior context. The current chat " +
          "remains accessible at its run URL if you ever want to revisit it.",
      )
    ) {
      return;
    }
    setResettingChat(true);
    try {
      const run = await createRun(projectId);
      // Skip ETL prompt on the new run — the project's photos are already
      // analyzed, so the new chat lands directly in the open chat phase.
      router.push(`/projects/${projectId}/runs/${run.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setResettingChat(false);
    }
  }

  return (
    <section className="flex h-full flex-col gap-3 overflow-hidden">
      <BookmarkBanner projectId={projectId} runId={runId} />
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <StatusBadge status={status} />
          {compacting && (
            <span
              className="inline-flex w-fit items-center gap-1.5 rounded border border-indigo-400 bg-indigo-950/40 px-2 py-1 font-mono text-xs font-medium text-indigo-100"
              title="Compacting earlier conversation history to keep the prompt bounded. Takes a few seconds."
            >
              <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-indigo-300" />
              compacting…
            </span>
          )}
          <button
            type="button"
            onClick={downloadChat}
            disabled={bubbles.length === 0}
            title={
              bubbles.length === 0
                ? "Chat is empty — nothing to download yet"
                : "Download the full chat transcript as a Markdown file"
            }
            className="rounded border border-zinc-500 bg-zinc-800/60 px-2.5 py-1 text-xs font-medium text-zinc-100 hover:border-emerald-500 hover:bg-emerald-950/40 hover:text-emerald-200 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-zinc-500 disabled:hover:bg-zinc-800/60 disabled:hover:text-zinc-100"
          >
            ↓ Download chat
          </button>
          <button
            type="button"
            onClick={() => void resetChat()}
            disabled={resettingChat}
            title={
              "Start a fresh chat on this project. Photos, analyses, and slides " +
              "are preserved — only the conversation history resets so the model " +
              "doesn't carry prior context."
            }
            className="rounded border border-zinc-500 bg-zinc-800/60 px-2.5 py-1 text-xs font-medium text-zinc-100 hover:border-amber-500 hover:bg-amber-950/40 hover:text-amber-200 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {resettingChat ? "Starting…" : "↻ Reset chat"}
          </button>
          {isWorking && (
            <button
              type="button"
              onClick={() => void cancelTurn()}
              disabled={cancelling}
              title={
                "Stop the current agent turn (soft cancel — in-flight tools " +
                "finish cleanly). Use this if the agent went down the wrong path."
              }
              className="rounded border border-red-400 bg-red-900/70 px-2.5 py-1 text-xs font-semibold text-red-50 hover:border-red-300 hover:bg-red-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-50"
            >
              {cancelling ? "Cancelling…" : "■ Cancel"}
            </button>
          )}
        </div>
        <label className="flex items-center gap-1.5 text-xs text-zinc-300">
          <input
            type="checkbox"
            checked={showDebug}
            onChange={(e) => setShowDebug(e.target.checked)}
            className="h-3.5 w-3.5 accent-emerald-500"
          />
          Show tool calls / raw events
        </label>
      </div>

      {isWorking && <WorkingBanner status={status} todos={todos} />}

      {todos.length > 0 && <TodoChecklist todos={todos} live={isWorking} />}

      {deckPath && (
        <div className="rounded-lg border border-emerald-700 bg-emerald-950/30 p-3">
          <div className="text-[10px] uppercase tracking-wider text-emerald-400">Deck ready</div>
          <p className="mt-1 truncate font-mono text-[11px] text-zinc-400">{deckPath}</p>
          <div className="mt-2 flex gap-2">
            <a
              href={runDeckUrl(projectId, runId)}
              target="_blank"
              rel="noopener"
              className="rounded bg-emerald-500 px-3 py-1 text-[11px] font-medium text-zinc-950 hover:bg-emerald-400"
            >
              View deck →
            </a>
          </div>
        </div>
      )}

      <div
        ref={scrollRef}
        className="flex-1 space-y-3 overflow-y-auto rounded border border-zinc-800 bg-zinc-900 p-3"
      >
        {bubbles.length === 0 && !showDebug ? (
          <p className="text-xs text-zinc-500">Waiting for the agent to greet you…</p>
        ) : (
          <>
            {bubbles.map((b) => (
              <ChatBubbleRow key={b.id} bubble={b} />
            ))}
            {showDebug && <DebugEventLog rawEvents={rawEvents} />}
          </>
        )}
      </div>

      {pending ? (
        <InterruptCard
          themes={pending.themes}
          onSubmit={onSubmitDecisions}
          disabled={status !== "awaiting-interrupt"}
        />
      ) : (
        <ChatInput
          value={input}
          onChange={setInput}
          onSend={onSendMessage}
          disabled={!canChat}
          placeholderHint={status}
        />
      )}

      {error && (
        <ErrorCard
          error={error}
          onDismiss={() => {
            setError(null);
            // Only flip back to idle if the error is what put us in error
            // mode; if we're awaiting an interrupt with a transient parse
            // failure, leave the interrupt state alone.
            if (status === "error") setStatus("idle");
          }}
        />
      )}
    </section>
  );
}

function ErrorCard({ error, onDismiss }: { error: string; onDismiss: () => void }) {
  const parsed = parseErrorEvent(error);
  const title = friendlyErrorTitle(parsed);
  const isQuota = parsed.category === "quota";
  const isAuth = parsed.category === "auth";
  const accent = isQuota || isAuth ? "amber" : "red";
  // Cheap dynamic-class trick avoided in favor of explicit pairs so
  // Tailwind's JIT actually picks the utilities up at build time.
  const cls = {
    border: accent === "amber" ? "border-amber-700" : "border-red-700",
    bg: accent === "amber" ? "bg-amber-950/40" : "bg-red-950/40",
    text: accent === "amber" ? "text-amber-200" : "text-red-200",
    title: accent === "amber" ? "text-amber-400" : "text-red-400",
    body: accent === "amber" ? "text-amber-100" : "text-red-100",
    hint: accent === "amber" ? "text-amber-300/80" : "text-red-300/80",
    button:
      accent === "amber"
        ? "border-amber-700 text-amber-200 hover:bg-amber-900/40"
        : "border-red-700 text-red-200 hover:bg-red-900/40",
    detailSummary:
      accent === "amber"
        ? "text-amber-400/70 hover:text-amber-300"
        : "text-red-400/70 hover:text-red-300",
    pre:
      accent === "amber"
        ? "border-amber-900/60 bg-amber-950 text-amber-300"
        : "border-red-900/60 bg-red-950 text-red-300",
  };
  return (
    <div className={`rounded border ${cls.border} ${cls.bg} p-3 text-xs ${cls.text}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className={`text-[10px] uppercase tracking-wider ${cls.title}`}>{title}</div>
          <p className={`mt-1 break-words ${cls.body}`}>{parsed.message}</p>
          {isQuota && (
            <div className={`mt-2 space-y-1 text-[11px] ${cls.hint}`}>
              <p>
                The active LLM provider (and any configured fallback) rejected the call as
                out-of-credit / over-quota. The agent can&apos;t respond until you top up or switch
                keys. Check billing:
              </p>
              <ul className="ml-4 list-disc">
                <li>
                  <a
                    href="https://console.anthropic.com/settings/billing"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="underline hover:no-underline"
                  >
                    Anthropic Console → Billing
                  </a>
                </li>
                <li>
                  <a
                    href="https://platform.openai.com/settings/organization/billing/overview"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="underline hover:no-underline"
                  >
                    OpenAI Platform → Billing
                  </a>
                </li>
              </ul>
              <p>
                After topping up, dismiss this banner and re-send your last message — the
                conversation state is preserved.
              </p>
            </div>
          )}
          {isAuth && (
            <p className={`mt-1 text-[11px] ${cls.hint}`}>
              The API key is invalid, revoked, or missing. Verify
              <code className="mx-1 rounded bg-zinc-800/60 px-1 py-0.5 font-mono text-[10px]">
                ANTHROPIC_API_KEY
              </code>
              (and any fallback provider keys) in the agent&apos;s <code>.env</code>, then restart{" "}
              <code>make dev-agent</code>.
            </p>
          )}
          {parsed.transient && !isQuota && (
            <p className={`mt-1 text-[11px] ${cls.hint}`}>
              Looks transient — retrying usually works.
            </p>
          )}
          <details className="mt-2">
            <summary
              className={`cursor-pointer text-[10px] uppercase tracking-wider ${cls.detailSummary}`}
            >
              Raw payload
            </summary>
            <pre
              className={`mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded border ${cls.pre} p-2 font-mono text-[10px] leading-snug`}
            >
              {error}
            </pre>
          </details>
        </div>
        <button
          type="button"
          onClick={onDismiss}
          className={`shrink-0 rounded border px-2 py-1 text-[11px] ${cls.button}`}
        >
          Dismiss
        </button>
      </div>
    </div>
  );
}

function ChatBubbleRow({ bubble }: { bubble: ChatBubble }) {
  if (bubble.role === "tool") return <ToolResultCard bubble={bubble} />;
  const isUser = bubble.role === "user";
  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-[85%] break-words rounded-lg px-3 py-2 text-sm leading-relaxed ${
          isUser
            ? "whitespace-pre-wrap rounded-br-sm bg-emerald-600 text-zinc-50"
            : "rounded-bl-sm bg-zinc-800 text-zinc-100"
        }`}
      >
        {isUser ? bubble.text : <AssistantMarkdown text={bubble.text} />}
      </div>
    </div>
  );
}

function ToolResultCard({
  bubble,
}: {
  bubble: { id: string; role: "tool"; toolName: string | null; text: string; links: ToolLink[] };
}) {
  const label = bubble.toolName ?? "tool";
  const linkCount = bubble.links.length;
  return (
    <div className="flex justify-start">
      <div className="max-w-[95%] flex-1 rounded-lg border border-zinc-700 bg-zinc-950/60 px-3 py-2 text-sm text-zinc-300">
        <div className="flex items-center gap-2 text-[11px] uppercase tracking-wider text-zinc-500">
          <span>🔎 {label}</span>
          {linkCount > 0 && (
            <span className="font-mono text-zinc-600">
              · {linkCount} {linkCount === 1 ? "result" : "results"}
            </span>
          )}
        </div>
        {linkCount > 0 ? (
          <ul className="mt-2 space-y-1">
            {bubble.links.map((lnk, i) => {
              const parsed = safeParseUrl(lnk.url);
              const display = lnk.title ?? (parsed ? parsed.hostname + parsed.pathname : lnk.url);
              return (
                <li key={`${lnk.url}-${i}`} className="break-words text-xs leading-snug">
                  <a
                    href={lnk.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-emerald-400 underline hover:text-emerald-300"
                    title={lnk.url}
                  >
                    {display}
                  </a>
                  {lnk.title && parsed && (
                    <span className="ml-2 font-mono text-[10px] text-zinc-600">
                      {parsed.hostname}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="mt-1 text-xs text-zinc-500">No links in this result.</p>
        )}
        <details className="mt-2">
          <summary className="cursor-pointer text-[10px] uppercase tracking-wider text-zinc-600 hover:text-zinc-400">
            Raw output ({bubble.text.length} chars)
          </summary>
          <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded border border-zinc-800 bg-zinc-950 p-2 font-mono text-[10px] leading-snug text-zinc-400">
            {bubble.text}
          </pre>
        </details>
      </div>
    </div>
  );
}

// Markdown renderer for assistant bubbles. Tailwind doesn't style raw
// `<ul>` / `<strong>` / `<code>` by default (preflight resets them), so
// each element gets explicit classes. Code blocks stay inline-mono for
// short snippets; the SSE chunks arrive cumulatively so the markdown
// re-parses on every keystroke — keep this cheap.
function AssistantMarkdown({ text }: { text: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        p: ({ children }) => <p className="my-1 first:mt-0 last:mb-0">{children}</p>,
        ul: ({ children }) => (
          <ul className="my-1 list-disc space-y-1 pl-5 first:mt-0 last:mb-0">{children}</ul>
        ),
        ol: ({ children }) => (
          <ol className="my-1 list-decimal space-y-1 pl-5 first:mt-0 last:mb-0">{children}</ol>
        ),
        li: ({ children }) => <li className="leading-snug">{children}</li>,
        strong: ({ children }) => (
          <strong className="font-semibold text-zinc-50">{children}</strong>
        ),
        em: ({ children }) => <em className="italic">{children}</em>,
        h1: ({ children }) => (
          <h1 className="mb-1 mt-2 text-base font-semibold first:mt-0">{children}</h1>
        ),
        h2: ({ children }) => (
          <h2 className="mb-1 mt-2 text-sm font-semibold first:mt-0">{children}</h2>
        ),
        h3: ({ children }) => (
          <h3 className="mb-1 mt-2 text-sm font-semibold first:mt-0">{children}</h3>
        ),
        code: ({ children, className }) => {
          const isBlock = (className ?? "").includes("language-");
          if (isBlock) {
            return (
              <pre className="my-2 overflow-x-auto rounded border border-zinc-700 bg-zinc-950 p-2 font-mono text-[11px] leading-snug text-zinc-200 first:mt-0 last:mb-0">
                <code>{children}</code>
              </pre>
            );
          }
          return (
            <code className="rounded bg-zinc-950/60 px-1 py-0.5 font-mono text-[12px] text-emerald-300">
              {children}
            </code>
          );
        },
        a: ({ children, href }) => (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="text-emerald-400 underline hover:text-emerald-300"
          >
            {children}
          </a>
        ),
        blockquote: ({ children }) => (
          <blockquote className="my-1 border-l-2 border-zinc-600 pl-2 italic text-zinc-300">
            {children}
          </blockquote>
        ),
        hr: () => <hr className="my-2 border-zinc-700" />,
        table: ({ children }) => (
          <div className="my-2 overflow-x-auto">
            <table className="border-collapse text-xs">{children}</table>
          </div>
        ),
        th: ({ children }) => (
          <th className="border border-zinc-700 px-2 py-1 text-left font-semibold">{children}</th>
        ),
        td: ({ children }) => (
          <td className="border border-zinc-700 px-2 py-1 align-top">{children}</td>
        ),
      }}
    >
      {text}
    </ReactMarkdown>
  );
}

function DebugEventLog({ rawEvents }: { rawEvents: RawEvent[] }) {
  if (rawEvents.length === 0) return null;
  return (
    <details className="mt-2 rounded border border-zinc-800 bg-zinc-950 p-2">
      <summary className="cursor-pointer text-[10px] uppercase tracking-wider text-zinc-500">
        Raw events ({rawEvents.length})
      </summary>
      <ul className="mt-2 space-y-1 font-mono text-[10px] leading-snug text-zinc-400">
        {rawEvents.map((row) => (
          <li key={row.seq} className="whitespace-pre-wrap break-words">
            <span className="text-zinc-600">[{row.event}] </span>
            {row.data}
          </li>
        ))}
      </ul>
    </details>
  );
}

// SSR-safe absolute URL: render the path on the server + first client paint
// (so the markup matches), then upgrade to `window.location.href` after
// hydration. Reading `window` inline produced a hydration mismatch under
// Next 16 + React 19 in the bookmark blocks.
function useResumeUrl(projectId: string, runId: string): string {
  const fallback = `/projects/${projectId}/runs/${runId}`;
  const [url, setUrl] = useState<string>(fallback);
  useEffect(() => {
    setUrl(window.location.href);
  }, []);
  return url;
}

function LockedPane({
  projectId,
  runId,
  etl,
}: {
  projectId: string;
  runId: string;
  etl: { total: number; done: number; complete: boolean };
}) {
  const url = useResumeUrl(projectId, runId);
  const pct = etl.total === 0 ? 0 : Math.round((etl.done / etl.total) * 100);
  return (
    <section className="flex h-full flex-col items-stretch justify-center gap-4 px-2">
      <div className="rounded-lg border border-zinc-800 bg-zinc-900 p-5 text-sm text-zinc-300">
        <h2 className="text-base font-medium text-zinc-100">Analyzing your photos…</h2>
        <p className="mt-2 text-zinc-400">
          The agent is extracting text + visual content from each uploaded image. Chat opens once
          every photo is analyzed.
        </p>
        <div className="mt-4 text-xs text-zinc-500">
          {etl.total === 0
            ? "Waiting for uploads to be detected…"
            : `Progress — ${etl.done} of ${etl.total} done (${pct}%)`}
        </div>
        {etl.total > 0 && (
          <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-zinc-800">
            <div className="h-full bg-emerald-500 transition-all" style={{ width: `${pct}%` }} />
          </div>
        )}
      </div>
      <div className="rounded-lg border border-emerald-800/50 bg-emerald-950/30 p-4 text-sm">
        <div className="text-[10px] uppercase tracking-wider text-emerald-400">
          Bookmark this page
        </div>
        <p className="mt-1 text-zinc-300">
          You can close this tab. Reopening this URL resumes the same project + chat:
        </p>
        <CopyableUrl url={url} />
      </div>
    </section>
  );
}

function BookmarkBanner({ projectId, runId }: { projectId: string; runId: string }) {
  const url = useResumeUrl(projectId, runId);
  return (
    <div className="flex flex-wrap items-center gap-2 rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-[11px] text-zinc-500">
      <span>Bookmark to resume:</span>
      <CopyableUrl url={url} variant="inline" />
    </div>
  );
}

function CopyableUrl({ url, variant = "block" }: { url: string; variant?: "inline" | "block" }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Older browsers / non-secure contexts: fall back to a select+copy.
      const el = document.createElement("textarea");
      el.value = url;
      el.setAttribute("readonly", "");
      el.style.position = "fixed";
      el.style.opacity = "0";
      document.body.appendChild(el);
      el.select();
      try {
        document.execCommand("copy");
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      } finally {
        document.body.removeChild(el);
      }
    }
  }

  if (variant === "inline") {
    return (
      <button
        type="button"
        onClick={copy}
        title={copied ? "Copied!" : "Click to copy"}
        className="flex min-w-0 items-center gap-1.5 truncate rounded font-mono text-zinc-300 transition-colors hover:text-emerald-300"
      >
        <span className="truncate">{url}</span>
        <span
          aria-hidden
          className={`shrink-0 font-sans text-[10px] ${copied ? "text-emerald-400" : "text-zinc-500"}`}
        >
          {copied ? "✓ copied" : "📋 copy"}
        </span>
      </button>
    );
  }

  // block variant — used by LockedPane where the URL gets its own card.
  return (
    <button
      type="button"
      onClick={copy}
      title={copied ? "Copied!" : "Click to copy this URL"}
      className="mt-2 block w-full break-all rounded border border-zinc-800 bg-zinc-950 px-2 py-1.5 text-left font-mono text-[11px] text-emerald-300 transition-colors hover:border-emerald-700 hover:bg-emerald-950/30"
    >
      {url}
      <span
        aria-hidden
        className={`ml-2 font-sans text-[10px] ${copied ? "text-emerald-400" : "text-zinc-500"}`}
      >
        {copied ? "✓ copied" : "📋 click to copy"}
      </span>
    </button>
  );
}

function StatusBadge({ status }: { status: RunStatus }) {
  // Each state pairs a saturated border with a near-white text. The
  // previous palette used zinc-400 for idle/locked, which read as
  // muted "disabled-ish" text against the dark surface — fine as
  // chrome but easy to miss when actually scanning state. Bumping to
  // zinc-100 keeps the badge legible while letting the colored
  // states (emerald, amber, red) still own the active signal.
  const colors: Record<RunStatus, string> = {
    locked: "border-zinc-500 text-zinc-100 bg-zinc-800/60",
    streaming: "border-emerald-500 text-emerald-200 bg-emerald-950/40",
    "awaiting-interrupt": "border-amber-500 text-amber-200 bg-amber-950/40",
    idle: "border-zinc-500 text-zinc-100 bg-zinc-800/60",
    error: "border-red-500 text-red-200 bg-red-950/40",
  };
  return (
    <span
      className={`inline-block w-fit rounded border px-2 py-1 font-mono text-xs font-medium ${colors[status]}`}
    >
      {status}
    </span>
  );
}

function WorkingBanner({ status, todos }: { status: RunStatus; todos: TodoItem[] }) {
  const isAwaitingInterrupt = status === "awaiting-interrupt";
  const hasTodos = todos.length > 0;
  const accent = isAwaitingInterrupt
    ? "border-amber-700 bg-amber-950/30 text-amber-100"
    : "border-emerald-700 bg-emerald-950/30 text-emerald-100";
  const iconColor = isAwaitingInterrupt ? "text-amber-300" : "text-emerald-300";
  // Banner is purely for status. When a TodoChecklist is visible it owns
  // the detail (current step + count); duplicating either here just
  // makes the same text appear twice. When there ARE no todos the
  // banner is the only progress indicator, so it gets the helpful
  // subline.
  const headline = isAwaitingInterrupt ? "Waiting for your input" : "Agent is working…";
  const subline = isAwaitingInterrupt
    ? "respond to the interrupt above to continue"
    : hasTodos
      ? "see plan below for details"
      : "chat input is locked until the agent finishes this turn";
  return (
    <div className={`flex items-center gap-3 rounded-lg border px-3 py-2 ${accent}`}>
      {isAwaitingInterrupt ? (
        <span className={`text-xl leading-none ${iconColor}`}>⏸</span>
      ) : (
        <svg
          className={`h-5 w-5 animate-spin ${iconColor}`}
          xmlns="http://www.w3.org/2000/svg"
          fill="none"
          viewBox="0 0 24 24"
        >
          <circle
            className="opacity-25"
            cx="12"
            cy="12"
            r="10"
            stroke="currentColor"
            strokeWidth="4"
          />
          <path
            className="opacity-75"
            fill="currentColor"
            d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z"
          />
        </svg>
      )}
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium">{headline}</div>
        <div className="text-[11px] opacity-80">{subline}</div>
      </div>
    </div>
  );
}

function TodoChecklist({ todos, live }: { todos: TodoItem[]; live: boolean }) {
  const completed = todos.filter((t) => t.status === "completed").length;
  return (
    <details open={live} className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2">
      <summary className="flex cursor-pointer items-center justify-between text-[10px] uppercase tracking-wider text-zinc-200">
        <span>Agent plan</span>
        <span className="font-mono text-zinc-400">
          {completed} / {todos.length}
        </span>
      </summary>
      <ul className="mt-2 space-y-1.5">
        {todos.map((t, i) => (
          <TodoRow key={i} todo={t} />
        ))}
      </ul>
    </details>
  );
}

function TodoRow({ todo }: { todo: TodoItem }) {
  const { content, status } = todo;
  let icon: ReactNode;
  let textClass = "";
  if (status === "completed") {
    // Completed still gets a line-through, but the text stays readable
    // (zinc-300 not zinc-500) so the user can scan what's been done.
    icon = <span className="text-emerald-400">✓</span>;
    textClass = "text-zinc-300 line-through decoration-zinc-600";
  } else if (status === "in_progress") {
    icon = (
      <svg
        className="h-3.5 w-3.5 animate-spin text-amber-300"
        xmlns="http://www.w3.org/2000/svg"
        fill="none"
        viewBox="0 0 24 24"
      >
        <circle
          className="opacity-25"
          cx="12"
          cy="12"
          r="10"
          stroke="currentColor"
          strokeWidth="4"
        />
        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z" />
      </svg>
    );
    textClass = "font-medium text-amber-200";
  } else {
    // Pending: was previously zinc-400 (text) + zinc-600 (icon) on
    // zinc-950/60 bg — illegible. Bump both up.
    icon = <span className="text-zinc-400">○</span>;
    textClass = "text-zinc-100";
  }
  return (
    <li className="flex items-start gap-2 text-xs leading-snug">
      <span className="mt-0.5 flex h-3.5 w-3.5 shrink-0 items-center justify-center">{icon}</span>
      <span className={textClass}>{content}</span>
    </li>
  );
}

function ChatInput({
  value,
  onChange,
  onSend,
  disabled,
  placeholderHint,
}: {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  disabled: boolean;
  placeholderHint: RunStatus;
}) {
  const placeholder =
    placeholderHint === "streaming"
      ? "agent is responding…"
      : placeholderHint === "awaiting-interrupt"
        ? "respond to the interrupt above to continue"
        : placeholderHint === "error"
          ? "dismiss the error above to continue"
          : "type a message — Enter to send, Shift+Enter for newline";
  return (
    <div className="flex gap-2">
      <textarea
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            if (!disabled) onSend();
          }
        }}
        disabled={disabled}
        rows={2}
        placeholder={placeholder}
        className="flex-1 resize-none rounded border border-zinc-800 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500 focus:outline-none disabled:cursor-not-allowed disabled:border-dashed disabled:border-zinc-700 disabled:bg-zinc-950 disabled:text-zinc-600"
      />
      <button
        onClick={onSend}
        disabled={disabled || !value.trim()}
        className="rounded bg-emerald-500 px-3 py-2 text-sm font-medium text-zinc-950 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
      >
        Send
      </button>
    </div>
  );
}

function extractThemes(payload: {
  interrupts?: Array<{
    value?: { tool_call?: { args?: { themes?: ThemeCandidate[] } } };
  }>;
}): ThemeCandidate[] {
  const interrupts = payload.interrupts ?? [];
  const first = interrupts[0];
  const themes = first?.value?.tool_call?.args?.themes;
  return Array.isArray(themes) ? themes : [];
}
