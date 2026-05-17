"use client";

import { useCallback, useEffect, useState } from "react";

import {
  artifactContentUrl,
  deleteArtifact,
  editImageAnalysis,
  listArtifacts,
  listImageAnalyses,
  redoImageAnalysis,
  type Artifact,
  type ImageAnalysis,
} from "../lib/api";

/**
 * Gallery of every uploaded image, joined with the latest extraction
 * analysis (if any). Thumbnails appear immediately on upload; the
 * structured analysis fills in as the extraction agent works through
 * each one. Each card lets the user:
 *
 * - delete the artifact if it was uploaded by mistake
 * - edit the analysis text fields (when an analysis exists)
 * - redo the analysis with a correction hint (when an analysis exists)
 *
 * Polls both artifacts + analyses on a short interval so partial state
 * is visible without an SSE round-trip. SSE wiring for the
 * `image_analysis_ready` custom event is a follow-up.
 */
const POLL_MS = 3000;

type LoadState = "loading" | "error" | "ok";

export function ImageCarouselPanel({ projectId }: { projectId: string }) {
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [analyses, setAnalyses] = useState<ImageAnalysis[]>([]);
  const [loadState, setLoadState] = useState<LoadState>("loading");
  const [polling, setPolling] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const [arts, anns] = await Promise.all([
        listArtifacts(projectId),
        listImageAnalyses(projectId),
      ]);
      // Only image-kind artifacts belong in the image gallery. Audio /
      // video artifacts (YouTube ingests, uploaded audio) appear in the
      // VideoIngestPanel.
      setArtifacts(arts.filter((a) => a.kind === "photo"));
      setAnalyses(anns);
      setLoadState("ok");
    } catch {
      setLoadState("error");
    }
  }, [projectId]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  useEffect(() => {
    if (!polling) return;
    const id = setInterval(refresh, POLL_MS);
    return () => clearInterval(id);
  }, [polling, refresh]);

  if (loadState === "loading") {
    return <p className="text-sm text-zinc-500">loading images…</p>;
  }
  if (loadState === "error") {
    return <p className="text-sm text-red-400">failed to load images</p>;
  }
  if (artifacts.length === 0) {
    return (
      <div className="rounded border border-zinc-800 bg-zinc-900 p-4 text-sm text-zinc-400">
        No images uploaded yet — drop some above and they&apos;ll appear here as thumbnails.
      </div>
    );
  }

  // Map artifact_id -> latest analysis (rows are already non-superseded
  // because the API returns only current rows).
  const byArtifact: Record<string, ImageAnalysis> = {};
  for (const a of analyses) byArtifact[a.artifact_id] = a;

  const analyzedCount = artifacts.filter((a) => byArtifact[a.id]).length;

  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <div className="text-xs text-zinc-500">
          {analyzedCount} / {artifacts.length} analyzed
        </div>
        <label className="flex cursor-pointer items-center gap-2 text-[11px] text-zinc-500">
          <input
            type="checkbox"
            checked={polling}
            onChange={(e) => setPolling(e.target.checked)}
            className="h-3 w-3 accent-emerald-500"
          />
          auto-refresh
        </label>
      </div>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {artifacts.map((art) => (
          <ImageCard
            key={art.id}
            artifact={art}
            analysis={byArtifact[art.id]}
            projectId={projectId}
            onChanged={refresh}
          />
        ))}
      </div>
    </div>
  );
}

function ImageCard({
  artifact,
  analysis,
  projectId,
  onChanged,
}: {
  artifact: Artifact;
  analysis: ImageAnalysis | undefined;
  projectId: string;
  onChanged: () => void | Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [redoing, setRedoing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleDelete() {
    const fileLabel = artifact.vfs_path.split("/").pop() ?? artifact.id;
    if (!confirm(`Delete this image (${fileLabel})? This can't be undone.`)) return;
    setDeleting(true);
    setError(null);
    try {
      await deleteArtifact(projectId, artifact.id);
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setDeleting(false);
    }
  }

  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900 p-3">
      <div className="flex items-start gap-3">
        <img
          src={artifactContentUrl(projectId, artifact.id)}
          alt={analysis?.slide_title ?? "image"}
          className="h-32 w-32 flex-shrink-0 rounded border border-zinc-800 object-cover"
        />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            {analysis ? (
              <>
                <span className="text-[10px] uppercase tracking-wider text-zinc-500">
                  attempt {analysis.attempt_number}
                </span>
                <span className="text-[10px] uppercase tracking-wider text-zinc-500">
                  · {analysis.layout}
                </span>
                {!analysis.confidence_low_high && (
                  <span className="rounded bg-amber-900/40 px-1.5 py-0.5 text-[9px] uppercase text-amber-300">
                    low confidence
                  </span>
                )}
              </>
            ) : (
              <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[9px] uppercase text-zinc-400">
                awaiting analysis
              </span>
            )}
          </div>
          {analysis?.slide_title && (
            <div className="mt-1 text-sm font-medium text-zinc-100">{analysis.slide_title}</div>
          )}
          {analysis && (
            <div className="mt-1 line-clamp-3 text-[11px] italic text-zinc-400">
              {analysis.visual_summary || "(no visual summary)"}
            </div>
          )}
          {!analysis && (
            <div className="mt-2 text-[11px] italic text-zinc-500">
              uploaded · {(artifact.byte_size / 1024 / 1024).toFixed(1)} MB ·{" "}
              {artifact.mime || "image"}
            </div>
          )}
        </div>
      </div>

      {analysis && (
        <details className="mt-3">
          <summary className="cursor-pointer text-[10px] uppercase tracking-wider text-zinc-500 hover:text-zinc-300">
            analysis fields
          </summary>
          <div className="mt-2 space-y-2 text-[11px] text-zinc-300">
            {analysis.bullets.length > 0 && (
              <div>
                <div className="text-[9px] uppercase text-zinc-500">bullets</div>
                <ul className="ml-4 list-disc text-zinc-300">
                  {analysis.bullets.map((b, i) => (
                    <li key={i}>{b}</li>
                  ))}
                </ul>
              </div>
            )}
            {analysis.chart_or_diagram && (
              <div>
                <div className="text-[9px] uppercase text-zinc-500">
                  chart_or_diagram ({analysis.chart_or_diagram.kind})
                </div>
                <p>{analysis.chart_or_diagram.description}</p>
                {analysis.chart_or_diagram.key_data_points.length > 0 && (
                  <ul className="ml-4 list-disc">
                    {analysis.chart_or_diagram.key_data_points.map((p, i) => (
                      <li key={i}>{p}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}
            {analysis.emphasis.length > 0 && (
              <div>
                <div className="text-[9px] uppercase text-zinc-500">emphasis</div>
                <div className="flex flex-wrap gap-1">
                  {analysis.emphasis.map((e, i) => (
                    <span
                      key={i}
                      className="rounded border border-amber-700/50 bg-amber-950/30 px-1.5 py-0.5 text-[10px] text-amber-300"
                    >
                      {e}
                    </span>
                  ))}
                </div>
              </div>
            )}
            {analysis.raw_text && (
              <div>
                <div className="text-[9px] uppercase text-zinc-500">raw_text</div>
                <pre className="whitespace-pre-wrap break-words rounded border border-zinc-800 bg-zinc-950 p-2 font-mono text-[10px] text-zinc-400">
                  {analysis.raw_text}
                </pre>
              </div>
            )}
            {analysis.user_notes && (
              <div>
                <div className="text-[9px] uppercase text-zinc-500">your notes</div>
                <p className="rounded border border-zinc-800 bg-zinc-950 p-2 text-[11px] text-zinc-300">
                  {analysis.user_notes}
                </p>
              </div>
            )}
            {analysis.user_correction_hint && (
              <div>
                <div className="text-[9px] uppercase text-zinc-500">last redo hint</div>
                <p className="italic text-zinc-500">{analysis.user_correction_hint}</p>
              </div>
            )}
          </div>
        </details>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {analysis && (
          <>
            <button
              onClick={() => setEditing(true)}
              disabled={editing || redoing || deleting}
              className="rounded border border-zinc-700 px-2 py-1 text-[10px] text-zinc-300 hover:border-zinc-500 disabled:opacity-50"
            >
              ✏️ edit
            </button>
            <button
              onClick={() => setRedoing(true)}
              disabled={editing || redoing || deleting}
              className="rounded border border-zinc-700 px-2 py-1 text-[10px] text-zinc-300 hover:border-zinc-500 disabled:opacity-50"
            >
              ↻ redo
            </button>
          </>
        )}
        <button
          onClick={handleDelete}
          disabled={editing || redoing || deleting}
          className="rounded border border-red-800 px-2 py-1 text-[10px] text-red-300 hover:border-red-600 hover:bg-red-950/40 disabled:opacity-50"
          title="Remove this image from the project"
        >
          {deleting ? "deleting…" : "🗑 delete"}
        </button>
        {analysis?.reviewed_at && (
          <span className="text-[9px] text-emerald-500">
            reviewed {new Date(analysis.reviewed_at).toLocaleTimeString()}
          </span>
        )}
      </div>

      {editing && analysis && (
        <EditForm
          analysis={analysis}
          projectId={projectId}
          onDone={async () => {
            setEditing(false);
            await onChanged();
          }}
          onCancel={() => setEditing(false)}
          onError={(e) => setError(e)}
        />
      )}
      {redoing && analysis && (
        <RedoForm
          analysis={analysis}
          projectId={projectId}
          onDone={async () => {
            setRedoing(false);
            await onChanged();
          }}
          onCancel={() => setRedoing(false)}
          onError={(e) => setError(e)}
        />
      )}
      {error && (
        <div className="mt-2 rounded border border-red-700 bg-red-950 px-2 py-1 font-mono text-[10px] text-red-300">
          {error}
        </div>
      )}
    </div>
  );
}

function EditForm({
  analysis,
  projectId,
  onDone,
  onCancel,
  onError,
}: {
  analysis: ImageAnalysis;
  projectId: string;
  onDone: () => Promise<void>;
  onCancel: () => void;
  onError: (e: string) => void;
}) {
  const [slideTitle, setSlideTitle] = useState(analysis.slide_title ?? "");
  const [visualSummary, setVisualSummary] = useState(analysis.visual_summary);
  const [userNotes, setUserNotes] = useState(analysis.user_notes ?? "");
  const [saving, setSaving] = useState(false);

  async function handleSave() {
    setSaving(true);
    try {
      await editImageAnalysis(projectId, analysis.id, {
        slide_title: slideTitle || null,
        visual_summary: visualSummary,
        user_notes: userNotes || null,
      });
      await onDone();
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mt-3 space-y-2 rounded border border-emerald-700/40 bg-zinc-950 p-3">
      <label className="block">
        <span className="text-[9px] uppercase tracking-wider text-zinc-500">slide title</span>
        <input
          value={slideTitle}
          onChange={(e) => setSlideTitle(e.target.value)}
          className="mt-1 block w-full rounded border border-zinc-800 bg-zinc-900 px-2 py-1 text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
        />
      </label>
      <label className="block">
        <span className="text-[9px] uppercase tracking-wider text-zinc-500">visual summary</span>
        <textarea
          value={visualSummary}
          onChange={(e) => setVisualSummary(e.target.value)}
          rows={3}
          className="mt-1 block w-full resize-none rounded border border-zinc-800 bg-zinc-900 px-2 py-1 text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
        />
      </label>
      <label className="block">
        <span className="text-[9px] uppercase tracking-wider text-zinc-500">your notes</span>
        <textarea
          value={userNotes}
          onChange={(e) => setUserNotes(e.target.value)}
          rows={2}
          placeholder="anything the agent should remember about this image"
          className="mt-1 block w-full resize-none rounded border border-zinc-800 bg-zinc-900 px-2 py-1 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500 focus:outline-none"
        />
      </label>
      <div className="flex gap-2">
        <button
          onClick={handleSave}
          disabled={saving}
          className="rounded bg-emerald-500 px-2 py-1 text-[10px] font-medium text-zinc-950 hover:bg-emerald-400 disabled:opacity-50"
        >
          {saving ? "saving…" : "save edit"}
        </button>
        <button
          onClick={onCancel}
          disabled={saving}
          className="rounded border border-zinc-700 px-2 py-1 text-[10px] text-zinc-400 hover:border-zinc-500"
        >
          cancel
        </button>
      </div>
    </div>
  );
}

function RedoForm({
  analysis,
  projectId,
  onDone,
  onCancel,
  onError,
}: {
  analysis: ImageAnalysis;
  projectId: string;
  onDone: () => Promise<void>;
  onCancel: () => void;
  onError: (e: string) => void;
}) {
  const [hint, setHint] = useState("");
  const [running, setRunning] = useState(false);

  async function handleRedo() {
    setRunning(true);
    try {
      await redoImageAnalysis(projectId, analysis.id, hint || null);
      await onDone();
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="mt-3 space-y-2 rounded border border-amber-700/40 bg-zinc-950 p-3">
      <div className="text-[10px] uppercase tracking-wider text-zinc-500">redo with hint</div>
      <textarea
        value={hint}
        onChange={(e) => setHint(e.target.value)}
        rows={2}
        placeholder='e.g. "you missed the chart in the bottom right" — leave blank to just retry'
        className="block w-full resize-none rounded border border-zinc-800 bg-zinc-900 px-2 py-1 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-amber-500 focus:outline-none"
      />
      <div className="flex gap-2">
        <button
          onClick={handleRedo}
          disabled={running}
          className="rounded bg-amber-500 px-2 py-1 text-[10px] font-medium text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
        >
          {running ? "redoing… (~10s)" : "↻ redo extraction"}
        </button>
        <button
          onClick={onCancel}
          disabled={running}
          className="rounded border border-zinc-700 px-2 py-1 text-[10px] text-zinc-400 hover:border-zinc-500"
        >
          cancel
        </button>
      </div>
    </div>
  );
}
