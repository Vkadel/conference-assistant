"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useEffect, useState, type ReactNode } from "react";

import { ArtifactUploader } from "../../../components/artifact-uploader";
import { ImageCarouselPanel } from "../../../components/image-carousel-panel";
import { VideoIngestPanel } from "../../../components/video-ingest-panel";
import { createRun, getProject, type Project } from "../../../lib/api";

export default function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const [project, setProject] = useState<Project | "loading" | "error">("loading");
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getProject(id)
      .then(setProject)
      .catch(() => setProject("error"));
  }, [id]);

  async function startRun() {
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

          <PhaseStepper current="extraction" />

          <section className="mt-8">
            <h2 className="text-xs uppercase tracking-wider text-zinc-500">1. Drop images</h2>
            <div className="mt-3">
              <ArtifactUploader projectId={id} />
            </div>
          </section>

          <section className="mt-8">
            <h2 className="text-xs uppercase tracking-wider text-zinc-500">2. Add public videos</h2>
            <p className="mt-2 text-sm text-zinc-400">
              Paste a YouTube URL to download the talk audio for transcription. Add as many as you
              want — each becomes a transcribable audio artifact alongside your photos.
            </p>
            <div className="mt-3">
              <VideoIngestPanel projectId={id} />
            </div>
          </section>

          <section className="mt-10">
            <h2 className="text-xs uppercase tracking-wider text-zinc-500">3. Start extraction</h2>
            <p className="mt-2 text-sm text-zinc-400">
              The agent analyzes each image (text + visual content). Results appear in the carousel
              below as they complete — edit notes or redo any image with a hint, then proceed to
              search and synthesis.
            </p>
            {error && (
              <div className="mt-3 rounded border border-red-700 bg-red-950 px-3 py-2 font-mono text-xs text-red-300">
                {error}
              </div>
            )}
            <button
              onClick={startRun}
              disabled={starting}
              className="mt-3 rounded bg-emerald-500 px-4 py-2 font-medium text-zinc-950 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {starting ? "starting…" : "Start agent run"}
            </button>
          </section>

          <section className="mt-10">
            <h2 className="text-xs uppercase tracking-wider text-zinc-500">4. Images</h2>
            <p className="mt-2 text-sm text-zinc-400">
              Thumbnails appear as soon as upload completes. Each card shows the structured analysis
              once extraction finishes. Use 🗑 to remove an image uploaded by mistake, ✏️ to edit an
              analysis, ↻ to redo it with a correction hint.
            </p>
            <div className="mt-4">
              <ImageCarouselPanel projectId={id} />
            </div>
          </section>
        </>
      )}
    </main>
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
