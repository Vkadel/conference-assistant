"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useEffect, useState } from "react";

import { ArtifactUploader } from "../../../components/artifact-uploader";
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

          <section className="mt-10">
            <h2 className="text-xs uppercase tracking-wider text-zinc-500">1. Drop slides</h2>
            <div className="mt-3">
              <ArtifactUploader projectId={id} />
            </div>
          </section>

          <section className="mt-10">
            <h2 className="text-xs uppercase tracking-wider text-zinc-500">2. Start the run</h2>
            <p className="mt-2 text-sm text-zinc-400">
              The agent will OCR each slide, propose 3-5 themes, and pause for you to confirm.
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
        </>
      )}
    </main>
  );
}
