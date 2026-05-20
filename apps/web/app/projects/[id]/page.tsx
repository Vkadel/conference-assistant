"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useCallback, useEffect, useState, type ReactNode } from "react";

import { ArtifactUploader } from "../../../components/artifact-uploader";
import { VideoIngestPanel } from "../../../components/video-ingest-panel";
import { createRun, getProject, listRuns, type Project, type RunSummary } from "../../../lib/api";

const RUN_POLL_MS = 4000;
const ACTIVE_STATUSES = new Set(["pending", "running"]);

export default function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const [project, setProject] = useState<Project | "loading" | "error">("loading");
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [photosUploading, setPhotosUploading] = useState(false);
  const [videosUploading, setVideosUploading] = useState(false);
  const uploading = photosUploading || videosUploading;
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refreshRuns = useCallback(async () => {
    try {
      const r = await listRuns(id);
      setRuns(r);
    } catch {
      // Non-fatal — the runs poll is purely a UX hint.
    }
  }, [id]);

  useEffect(() => {
    getProject(id)
      .then(setProject)
      .catch(() => setProject("error"));
  }, [id]);

  useEffect(() => {
    refreshRuns();
    const t = setInterval(refreshRuns, RUN_POLL_MS);
    return () => clearInterval(t);
  }, [refreshRuns]);

  const activeRun = runs.find((r) => ACTIVE_STATUSES.has(r.status));
  const latestRun = runs[0] ?? null;
  const resumableRun = activeRun ?? latestRun;

  async function startChat() {
    setStarting(true);
    setError(null);
    try {
      const run = await createRun(id);
      router.push(`/projects/${id}/runs/${run.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setStarting(false);
    }
  }

  function resumeChat() {
    if (!resumableRun) return;
    router.push(`/projects/${id}/runs/${resumableRun.id}`);
  }

  return (
    <main className="mx-auto max-w-2xl px-4 py-16">
      <Link href="/" className="text-xs text-zinc-500 hover:text-zinc-300">
        ← Confitt
      </Link>

      {project === "loading" && <p className="mt-8 text-sm text-zinc-500">loading…</p>}
      {project === "error" && (
        <p className="mt-8 text-sm text-red-400">project not found at {id}</p>
      )}
      {typeof project === "object" && (
        <>
          <h1 className="mt-4 text-3xl font-semibold tracking-tight">{project.name}</h1>
          <p className="mt-1 text-sm text-zinc-500">
            {project.year} · {project.dates_start} → {project.dates_end} ·{" "}
            {project.audience_profile}
          </p>

          <PhaseStepper current={resumableRun ? "extraction" : "extraction"} />

          <section className="mt-8">
            <h2 className="text-xs uppercase tracking-wider text-zinc-500">1. Drop images</h2>
            <div className="mt-3">
              <ArtifactUploader projectId={id} onUploadingChange={setPhotosUploading} />
            </div>
          </section>

          <section className="mt-8">
            <h2 className="text-xs uppercase tracking-wider text-zinc-500">2. Add public videos</h2>
            <p className="mt-2 text-sm text-zinc-400">
              Paste a YouTube URL to download the talk audio for transcription. Add as many as you
              want — each becomes a transcribable audio artifact alongside your photos.
            </p>
            <div className="mt-3">
              <VideoIngestPanel projectId={id} onUploadingChange={setVideosUploading} />
            </div>
          </section>

          <section className="mt-10">
            <h2 className="text-xs uppercase tracking-wider text-zinc-500">
              3. Build deck (chat with the agent)
            </h2>
            <p className="mt-2 text-sm text-zinc-400">
              When uploads are done, start a chat to build the deck. The agent analyzes every image
              and audio file, then walks you through slide-by-slide authoring — ask for a skeleton
              proposal or describe what you want directly. The chat persists; close the tab and come
              back to the same URL to continue.
            </p>

            <div className="mt-4 flex flex-col gap-3">
              {error && (
                <div className="rounded border border-red-700 bg-red-950 px-3 py-2 font-mono text-xs text-red-300">
                  {error}
                </div>
              )}

              {uploading && (
                <p className="text-xs text-amber-300">
                  Waiting for{" "}
                  {photosUploading && videosUploading
                    ? "photo uploads and YouTube downloads"
                    : photosUploading
                      ? "photo uploads"
                      : "YouTube downloads"}{" "}
                  to finish — the chat stays locked until every artifact is in the project.
                </p>
              )}

              {resumableRun ? (
                <ResumeBlock
                  run={resumableRun}
                  active={!!activeRun}
                  onResume={resumeChat}
                  disabled={starting || uploading}
                />
              ) : (
                <button
                  onClick={startChat}
                  disabled={starting || uploading}
                  className="w-fit rounded bg-emerald-500 px-4 py-2 text-sm font-medium text-zinc-950 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
                  title={
                    uploading
                      ? "Wait for uploads to finish"
                      : "Open chat and start building the deck"
                  }
                >
                  {starting ? "Starting…" : "Start chat"}
                </button>
              )}
            </div>
          </section>
        </>
      )}
    </main>
  );
}

function ResumeBlock({
  run,
  active,
  onResume,
  disabled,
}: {
  run: RunSummary;
  active: boolean;
  onResume: () => void;
  disabled: boolean;
}) {
  const label = active ? "Resume chat" : "Reopen last chat";
  const badge = active ? (
    <span className="rounded border border-emerald-700 bg-emerald-950/40 px-1.5 py-0.5 text-[10px] uppercase text-emerald-300">
      {run.status}
    </span>
  ) : (
    <span className="rounded border border-zinc-700 px-1.5 py-0.5 text-[10px] uppercase text-zinc-500">
      {run.status}
    </span>
  );
  return (
    <div className="rounded border border-zinc-800 bg-zinc-900 p-3">
      <div className="flex items-center gap-2 text-xs text-zinc-400">
        {badge}
        <span className="font-mono">{run.id.slice(0, 8)}</span>
        <span className="text-zinc-600">·</span>
        <span>started {new Date(run.started_at).toLocaleString()}</span>
      </div>
      <p className="mt-2 text-xs text-zinc-400">
        {active
          ? "There's already an active chat for this project. Open it to continue — starting a second one would run ETL twice against the same photos."
          : "A previous chat exists. Reopen it to continue editing the deck. Slides persist across sessions."}
      </p>
      <button
        onClick={onResume}
        disabled={disabled}
        className="mt-3 rounded bg-emerald-500 px-3 py-1.5 text-xs font-medium text-zinc-950 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
      >
        {label} →
      </button>
    </div>
  );
}

type Phase = "extraction" | "search" | "synthesis";

function PhaseStepper({ current }: { current: Phase }) {
  const phases: { key: Phase; label: string; hint: string }[] = [
    { key: "extraction", label: "Extraction", hint: "analyze every image" },
    { key: "search", label: "Search", hint: "external coverage" },
    { key: "synthesis", label: "Synthesis", hint: "themes → deck" },
  ];
  return (
    <ol className="mt-8 flex items-center gap-2 text-xs">
      {phases.map((p, i) => {
        const isCurrent = p.key === current;
        const isPast = phases.findIndex((q) => q.key === current) > i;
        return (
          <Step key={p.key} active={isCurrent} done={isPast}>
            <span className="font-medium">{p.label}</span>
            <span className="ml-1 text-[10px] text-zinc-500">— {p.hint}</span>
          </Step>
        );
      })}
    </ol>
  );
}

function Step({ active, done, children }: { active: boolean; done: boolean; children: ReactNode }) {
  let cls = "rounded border px-2 py-1 ";
  if (active) cls += "border-emerald-500 bg-emerald-900/30 text-emerald-300";
  else if (done) cls += "border-zinc-700 text-zinc-400";
  else cls += "border-zinc-800 text-zinc-600";
  return <li className={cls}>{children}</li>;
}
