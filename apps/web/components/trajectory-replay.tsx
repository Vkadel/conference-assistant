"use client";

import { useEffect, useState } from "react";

import { getTrajectory, type TrajectoryEvent } from "../lib/api";

export function TrajectoryReplay({ runId }: { runId: string }) {
  const [events, setEvents] = useState<TrajectoryEvent[] | "loading" | "error">("loading");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getTrajectory(runId)
      .then(setEvents)
      .catch((e) => {
        setEvents("error");
        setError(e instanceof Error ? e.message : String(e));
      });
  }, [runId]);

  if (events === "loading") {
    return <p className="text-xs text-zinc-500">loading trajectory…</p>;
  }
  if (events === "error") {
    return <p className="text-xs text-red-400">failed: {error}</p>;
  }
  if (events.length === 0) {
    return (
      <p className="text-xs text-zinc-500">
        No transcript rows for this run — agent may not have streamed yet.
      </p>
    );
  }

  return (
    <div className="rounded border border-zinc-800 bg-zinc-900 p-3">
      <div className="text-[10px] text-zinc-500">{events.length} events</div>
      <ul className="mt-2 max-h-[480px] space-y-1 overflow-y-auto">
        {events.map((evt) => (
          <li key={evt.seq} className="border-l border-zinc-800 pl-2">
            <details>
              <summary className="cursor-pointer font-mono text-[11px] text-zinc-400 hover:text-zinc-200">
                <span className="text-zinc-600">[{String(evt.seq).padStart(3, "0")}] </span>
                <span className="text-zinc-500">{evt.kind} </span>
                {evt.summary}
              </summary>
              <pre className="mt-1 max-h-64 overflow-auto rounded bg-zinc-950 p-2 font-mono text-[10px] leading-tight text-zinc-400">
                {JSON.stringify(evt.payload_jsonb, null, 2)}
              </pre>
            </details>
          </li>
        ))}
      </ul>
    </div>
  );
}
