"use client";

import { useEffect, useRef, useState } from "react";

import { runDeckUrl, runEventsUrl, runResumeUrl, type ThemeCandidate } from "../lib/api";
import { streamSSE, type SSEEvent } from "../lib/sse";

import { InterruptCard } from "./interrupt-card";

type RunStatus = "streaming" | "awaiting-interrupt" | "resuming" | "complete" | "error";

type PendingInterrupt = {
  interruptId: string;
  themes: ThemeCandidate[];
};

type EventRow = {
  seq: number;
  event: string;
  data: string;
};

// Matches the orchestrator's locked final-line format:
//   "Deck: dev-user/<project_id>/decks/<run_id>.html"
const _DECK_LINE_RE = /Deck:\s+([^\s]+\/decks\/[^\s]+\.html)/;

function _findDeckPath(events: EventRow[]): string | null {
  for (let i = events.length - 1; i >= 0; i--) {
    const row = events[i];
    if (!row) continue;
    const match = row.data.match(_DECK_LINE_RE);
    if (match && match[1]) return match[1];
  }
  return null;
}

export function ChatStream({ projectId, runId }: { projectId: string; runId: string }) {
  const [status, setStatus] = useState<RunStatus>("streaming");
  const [events, setEvents] = useState<EventRow[]>([]);
  const [pending, setPending] = useState<PendingInterrupt | null>(null);
  const [error, setError] = useState<string | null>(null);
  const seqRef = useRef(0);
  const startedRef = useRef(false);

  function appendEvent(event: string, data: string) {
    const seq = seqRef.current++;
    setEvents((prev) => [...prev, { seq, event, data }]);
  }

  async function consume(generator: AsyncGenerator<SSEEvent>) {
    for await (const evt of generator) {
      appendEvent(evt.event, evt.data);
      if (evt.event === "interrupt") {
        try {
          const parsed = JSON.parse(evt.data) as {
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
          return; // pause until user resumes
        } catch (err) {
          setError(`Bad interrupt payload: ${err instanceof Error ? err.message : String(err)}`);
        }
      } else if (evt.event === "error") {
        setStatus("error");
        setError(evt.data);
        return;
      }
    }
    setStatus("complete");
  }

  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;
    consume(streamSSE(runEventsUrl(projectId, runId))).catch((err) => {
      setStatus("error");
      setError(err instanceof Error ? err.message : String(err));
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function onSubmitDecisions(response: {
    accepted: number[];
    rejected: number[];
    edited: Record<string, string>;
  }) {
    if (!pending) return;
    const interruptId = pending.interruptId;
    setPending(null);
    setStatus("resuming");
    try {
      await consume(
        streamSSE(runResumeUrl(projectId, runId), {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ interrupt_id: interruptId, response }),
        }),
      );
    } catch (err) {
      setStatus("error");
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  const deckPath = _findDeckPath(events);

  return (
    <div className="space-y-4">
      <StatusBadge status={status} />

      {deckPath && (
        <div className="rounded-lg border border-emerald-700 bg-emerald-950/30 p-4">
          <div className="text-xs uppercase tracking-wider text-emerald-400">Deck ready</div>
          <p className="mt-1 font-mono text-[11px] text-zinc-400">{deckPath}</p>
          <div className="mt-3 flex gap-2">
            <a
              href={runDeckUrl(projectId, runId)}
              target="_blank"
              rel="noopener"
              className="rounded bg-emerald-500 px-3 py-1.5 text-xs font-medium text-zinc-950 hover:bg-emerald-400"
            >
              View deck →
            </a>
            <a
              href={runDeckUrl(projectId, runId, { download: true })}
              className="rounded border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
            >
              Download .html
            </a>
          </div>
        </div>
      )}

      {events.length > 0 && (
        <div className="rounded border border-zinc-800 bg-zinc-900 p-3">
          <div className="text-xs uppercase tracking-wider text-zinc-500">Event log</div>
          <ul className="mt-2 max-h-96 space-y-1 overflow-y-auto font-mono text-[11px] leading-snug text-zinc-400">
            {events.map((row) => (
              <li key={row.seq} className="truncate">
                <span className="text-zinc-600">[{row.event}] </span>
                {row.data}
              </li>
            ))}
          </ul>
        </div>
      )}

      {pending && (
        <InterruptCard
          themes={pending.themes}
          onSubmit={onSubmitDecisions}
          disabled={status !== "awaiting-interrupt"}
        />
      )}

      {error && (
        <div className="rounded border border-red-700 bg-red-950 px-3 py-2 font-mono text-xs text-red-300">
          {error}
        </div>
      )}
    </div>
  );
}

function StatusBadge({ status }: { status: RunStatus }) {
  const colors: Record<RunStatus, string> = {
    streaming: "border-emerald-700 text-emerald-300",
    "awaiting-interrupt": "border-amber-700 text-amber-300",
    resuming: "border-emerald-700 text-emerald-300",
    complete: "border-zinc-700 text-zinc-300",
    error: "border-red-700 text-red-300",
  };
  return (
    <div
      className={`inline-block rounded border px-2 py-1 font-mono text-[10px] ${colors[status]}`}
    >
      {status}
    </div>
  );
}

function extractThemes(payload: unknown): ThemeCandidate[] {
  if (!payload || typeof payload !== "object") return [];
  const obj = payload as { interrupts?: Array<{ value?: unknown }> };
  const first = obj.interrupts?.[0]?.value;
  if (!first || typeof first !== "object") return [];
  const toolCall = (first as { tool_call?: { args?: { themes?: unknown } } }).tool_call;
  const themes = toolCall?.args?.themes;
  if (!Array.isArray(themes)) return [];
  return themes.filter((t): t is ThemeCandidate => {
    return (
      typeof t === "object" &&
      t !== null &&
      typeof (t as ThemeCandidate).claim === "string" &&
      Array.isArray((t as ThemeCandidate).evidence_refs)
    );
  });
}
