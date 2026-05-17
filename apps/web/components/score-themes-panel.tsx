"use client";

import { useState } from "react";

import {
  runJudge,
  submitLabel,
  type QualityLabel,
  type RubricScores,
  type ScoreData,
  type ThemeForScoring,
} from "../lib/api";

const _RUBRIC_DIMS: Array<{ key: keyof RubricScores; label: string; hint: string }> = [
  {
    key: "non_obvious",
    label: "Non-obvious",
    hint: "Could a non-attendee infer this from a single source?",
  },
  {
    key: "synthesizing",
    label: "Synthesizing",
    hint: "Draws from multiple sources?",
  },
  { key: "specific", label: "Specific", hint: "Names, numbers, mechanisms?" },
  {
    key: "audience_relevant",
    label: "Audience-relevant",
    hint: "Matters for the stated audience?",
  },
  {
    key: "actionable",
    label: "Actionable/surprising",
    hint: "Would the audience think or act differently?",
  },
];

export function ScoreThemesPanel({
  data,
  runId,
  onLabelSubmitted,
}: {
  data: ScoreData;
  runId: string;
  onLabelSubmitted: () => void;
}) {
  const [judging, setJudging] = useState(false);
  const [judgeError, setJudgeError] = useState<string | null>(null);

  async function handleRunJudge() {
    setJudging(true);
    setJudgeError(null);
    try {
      await runJudge(runId);
      onLabelSubmitted();
    } catch (e) {
      setJudgeError(e instanceof Error ? e.message : String(e));
    } finally {
      setJudging(false);
    }
  }

  if (data.themes.length === 0) {
    return (
      <div className="rounded border border-zinc-800 bg-zinc-900 p-4 text-sm text-zinc-400">
        No themes to score yet — this run hasn&apos;t emitted a <code>propose_themes</code>{" "}
        interrupt.
      </div>
    );
  }

  const labelsByThemeAndSource: Record<string, QualityLabel> = {};
  for (const l of data.labels) {
    labelsByThemeAndSource[`${l.theme_index}:${l.source}`] = l;
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="text-xs text-zinc-500">
          {data.themes.length} theme{data.themes.length === 1 ? "" : "s"}
        </div>
        <button
          onClick={handleRunJudge}
          disabled={judging}
          className="rounded border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {judging ? "Running judge…" : "Run LLM-judge"}
        </button>
      </div>
      {judgeError && (
        <div className="rounded border border-red-700 bg-red-950 px-3 py-2 font-mono text-xs text-red-300">
          {judgeError}
        </div>
      )}

      {data.themes.map((theme) => (
        <ThemeScoreCard
          key={theme.index}
          theme={theme}
          existingExpert={labelsByThemeAndSource[`${theme.index}:expert:vir`]}
          existingJudge={labelsByThemeAndSource[`${theme.index}:llm_judge:v0`]}
          onSubmit={onLabelSubmitted}
          runId={runId}
        />
      ))}
    </div>
  );
}

function ThemeScoreCard({
  theme,
  existingExpert,
  existingJudge,
  onSubmit,
  runId,
}: {
  theme: ThemeForScoring;
  existingExpert?: QualityLabel;
  existingJudge?: QualityLabel;
  onSubmit: () => void;
  runId: string;
}) {
  const [wouldUse, setWouldUse] = useState<boolean | null>(existingExpert?.would_use ?? null);
  const [whatsMissing, setWhatsMissing] = useState<string>(existingExpert?.whats_missing ?? "");
  const [rubricOpen, setRubricOpen] = useState(false);
  const [rubric, setRubric] = useState<Partial<RubricScores>>(
    (existingExpert?.rubric_jsonb as Partial<RubricScores>) ?? {},
  );
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit() {
    if (wouldUse === null) return;
    setSubmitting(true);
    setError(null);
    try {
      await submitLabel(runId, {
        theme_index: theme.index,
        would_use: wouldUse,
        whats_missing: wouldUse ? null : whatsMissing.trim() || null,
        rubric: Object.keys(rubric).length === 5 ? (rubric as RubricScores) : null,
      });
      onSubmit();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900 p-4">
      <div className="text-xs uppercase tracking-wider text-zinc-500">Theme {theme.index + 1}</div>
      <p className="mt-2 text-sm text-zinc-100">{theme.claim}</p>
      {theme.evidence_refs.length > 0 && (
        <div className="mt-2 font-mono text-[10px] text-zinc-500">
          evidence: {theme.evidence_refs.join(", ")}
        </div>
      )}

      <div className="mt-4 flex gap-2">
        <button
          onClick={() => setWouldUse(true)}
          className={`rounded border px-3 py-1.5 text-xs ${
            wouldUse === true
              ? "border-emerald-500 bg-emerald-900/40 text-emerald-300"
              : "border-zinc-700 text-zinc-400 hover:border-emerald-700"
          }`}
        >
          would use ✓
        </button>
        <button
          onClick={() => setWouldUse(false)}
          className={`rounded border px-3 py-1.5 text-xs ${
            wouldUse === false
              ? "border-red-500 bg-red-900/40 text-red-300"
              : "border-zinc-700 text-zinc-400 hover:border-red-700"
          }`}
        >
          would not use ✗
        </button>
      </div>

      {wouldUse === false && (
        <textarea
          value={whatsMissing}
          onChange={(e) => setWhatsMissing(e.target.value)}
          placeholder="what's missing (one line) — the iteration signal"
          rows={2}
          className="mt-3 block w-full resize-none rounded border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500 focus:outline-none"
        />
      )}

      <details
        className="mt-3"
        open={rubricOpen}
        onToggle={(e) => setRubricOpen((e.target as HTMLDetailsElement).open)}
      >
        <summary className="cursor-pointer text-[10px] uppercase tracking-wider text-zinc-500 hover:text-zinc-300">
          5-dim rubric (optional diagnostic)
        </summary>
        <div className="mt-3 space-y-2">
          {_RUBRIC_DIMS.map((dim) => (
            <div key={dim.key} className="flex items-center gap-3">
              <div className="w-32 text-[11px] text-zinc-400" title={dim.hint}>
                {dim.label}
              </div>
              {[1, 2, 3, 4, 5].map((n) => (
                <button
                  key={n}
                  onClick={() => setRubric((p) => ({ ...p, [dim.key]: n }))}
                  className={`h-6 w-6 rounded border text-[10px] ${
                    rubric[dim.key] === n
                      ? "border-emerald-500 bg-emerald-900/40 text-emerald-300"
                      : "border-zinc-700 text-zinc-500 hover:border-zinc-600"
                  }`}
                >
                  {n}
                </button>
              ))}
            </div>
          ))}
        </div>
      </details>

      <div className="mt-4 flex items-center gap-3">
        <button
          onClick={handleSubmit}
          disabled={wouldUse === null || submitting}
          className="rounded bg-emerald-500 px-3 py-1.5 text-xs font-medium text-zinc-950 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {submitting ? "Saving…" : existingExpert ? "Update label" : "Save label"}
        </button>
        {existingExpert && (
          <span className="text-[10px] text-zinc-500">
            last saved {new Date(existingExpert.created_at).toLocaleTimeString()}
          </span>
        )}
      </div>

      {error && (
        <div className="mt-2 rounded border border-red-700 bg-red-950 px-2 py-1 font-mono text-[10px] text-red-300">
          {error}
        </div>
      )}

      {existingJudge && (
        <div className="mt-4 rounded border border-zinc-800 bg-zinc-950 p-3">
          <div className="text-[10px] uppercase tracking-wider text-zinc-500">LLM-judge says</div>
          <div className="mt-1 text-xs">
            <span className={existingJudge.would_use ? "text-emerald-400" : "text-red-400"}>
              {existingJudge.would_use ? "would use" : "would not use"}
            </span>
            {existingJudge.whats_missing && (
              <span className="text-zinc-400"> — {existingJudge.whats_missing}</span>
            )}
          </div>
          {existingJudge.rubric_jsonb && (
            <div className="mt-2 font-mono text-[10px] text-zinc-500">
              {Object.entries(existingJudge.rubric_jsonb).map(([k, v]) => (
                <span key={k} className="mr-3">
                  {k}: {String(v)}
                </span>
              ))}
            </div>
          )}
          {existingExpert && existingExpert.would_use !== existingJudge.would_use && (
            <div className="mt-2 rounded border border-amber-700 bg-amber-950/40 px-2 py-1 text-[10px] text-amber-300">
              disagreement with you — useful rubric-ambiguity signal
            </div>
          )}
        </div>
      )}
    </div>
  );
}
