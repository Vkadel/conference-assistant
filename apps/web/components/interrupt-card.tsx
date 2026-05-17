"use client";

import { useState } from "react";

import type { ThemeCandidate } from "../lib/api";

export type ThemeDecision = "accept" | "reject";

export function InterruptCard({
  themes,
  onSubmit,
  disabled,
}: {
  themes: ThemeCandidate[];
  onSubmit: (response: {
    accepted: number[];
    rejected: number[];
    edited: Record<string, string>;
  }) => void;
  disabled?: boolean;
}) {
  const [decisions, setDecisions] = useState<Record<number, ThemeDecision>>(
    Object.fromEntries(themes.map((_, i) => [i, "accept"])),
  );
  const [edited, setEdited] = useState<Record<number, string>>({});

  return (
    <div className="rounded-lg border border-amber-700 bg-amber-950/30 p-4">
      <div className="text-xs uppercase tracking-wider text-amber-400">Confirm themes</div>
      <p className="mt-1 text-sm text-zinc-300">
        The agent paused — accept or reject each theme. Edit a claim inline if you want to refine
        it.
      </p>

      <ul className="mt-4 space-y-3">
        {themes.map((theme, i) => {
          const decision = decisions[i] ?? "accept";
          const claim = edited[i] ?? theme.claim;
          return (
            <li key={i} className="rounded border border-zinc-800 bg-zinc-950 p-3">
              <textarea
                value={claim}
                onChange={(e) => setEdited((prev) => ({ ...prev, [i]: e.target.value }))}
                rows={2}
                className="block w-full resize-none bg-transparent text-sm text-zinc-100 focus:outline-none"
              />
              {theme.evidence_refs.length > 0 && (
                <div className="mt-2 font-mono text-[10px] text-zinc-500">
                  evidence: {theme.evidence_refs.join(", ")}
                </div>
              )}
              <div className="mt-2 flex gap-2">
                <DecisionButton
                  active={decision === "accept"}
                  onClick={() => setDecisions((d) => ({ ...d, [i]: "accept" }))}
                  variant="accept"
                >
                  accept
                </DecisionButton>
                <DecisionButton
                  active={decision === "reject"}
                  onClick={() => setDecisions((d) => ({ ...d, [i]: "reject" }))}
                  variant="reject"
                >
                  reject
                </DecisionButton>
                <span className="ml-auto text-[10px] text-zinc-600">
                  confidence {theme.confidence.toFixed(2)}
                </span>
              </div>
            </li>
          );
        })}
      </ul>

      <button
        disabled={disabled}
        onClick={() => {
          const accepted = themes
            .map((_, i) => i)
            .filter((i) => (decisions[i] ?? "accept") === "accept");
          const rejected = themes.map((_, i) => i).filter((i) => decisions[i] === "reject");
          const editedDict: Record<string, string> = {};
          for (const i of accepted) {
            const newClaim = edited[i];
            if (newClaim !== undefined && newClaim !== themes[i]?.claim) {
              editedDict[String(i)] = newClaim;
            }
          }
          onSubmit({ accepted, rejected, edited: editedDict });
        }}
        className="mt-4 rounded bg-amber-500 px-4 py-2 font-medium text-zinc-950 hover:bg-amber-400 disabled:cursor-not-allowed disabled:opacity-50"
      >
        Submit decisions
      </button>
    </div>
  );
}

function DecisionButton(props: {
  active: boolean;
  onClick: () => void;
  variant: "accept" | "reject";
  children: React.ReactNode;
}) {
  const accentColors =
    props.variant === "accept"
      ? props.active
        ? "border-emerald-500 bg-emerald-900/40 text-emerald-300"
        : "border-zinc-700 text-zinc-500 hover:border-emerald-700"
      : props.active
        ? "border-red-500 bg-red-900/40 text-red-300"
        : "border-zinc-700 text-zinc-500 hover:border-red-700";
  return (
    <button
      type="button"
      onClick={props.onClick}
      className={`rounded border px-2 py-1 text-xs ${accentColors}`}
    >
      {props.children}
    </button>
  );
}
