"use client";

import Link from "next/link";
import { use, useEffect, useState } from "react";

import { ScoreThemesPanel } from "../../../../../components/score-themes-panel";
import { TrajectoryReplay } from "../../../../../components/trajectory-replay";
import { getScoreData, type ScoreData } from "../../../../../lib/api";

export default function ScorePage({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = use(params);
  const [data, setData] = useState<ScoreData | "loading" | "error">("loading");
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    try {
      setData(await getScoreData(runId));
    } catch (e) {
      setData("error");
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  useEffect(() => {
    void refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (data === "loading") {
    return (
      <main className="mx-auto max-w-3xl px-4 py-10">
        <p className="text-sm text-zinc-500">loading run…</p>
      </main>
    );
  }
  if (data === "error") {
    return (
      <main className="mx-auto max-w-3xl px-4 py-10">
        <p className="text-sm text-red-400">failed: {error}</p>
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-3xl px-4 py-10">
      <Link
        href={`/projects/${data.project_id}/runs/${runId}`}
        className="text-xs text-zinc-500 hover:text-zinc-300"
      >
        ← Back to run
      </Link>
      <h1 className="mt-4 text-2xl font-semibold tracking-tight">Score themes</h1>
      <p className="mt-1 font-mono text-xs text-zinc-500">
        run: {runId} · audience: {data.audience_profile}
      </p>

      <section className="mt-8">
        <ScoreThemesPanel data={data} onLabelSubmitted={refresh} runId={runId} />
      </section>

      <section className="mt-12">
        <h2 className="text-xs uppercase tracking-wider text-zinc-500">Trajectory replay</h2>
        <p className="mt-1 text-xs text-zinc-500">
          Each sub-agent input/output for this run — collapsed for context, expand to see why a
          theme came out the way it did.
        </p>
        <div className="mt-4">
          <TrajectoryReplay runId={runId} />
        </div>
      </section>
    </main>
  );
}
