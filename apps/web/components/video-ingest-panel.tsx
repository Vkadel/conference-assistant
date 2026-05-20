"use client";

import { useCallback, useEffect, useState } from "react";

import { deleteArtifact, ingestYoutube, listArtifacts, type Artifact } from "../lib/api";

/**
 * Add and review public-video ingestion points (currently YouTube only).
 *
 * Each ingestion downloads audio via yt-dlp on the API side and creates
 * an `audio` artifact whose `source_jsonb` carries the video metadata
 * (video_id, original_url, title when YOUTUBE_API_KEY is configured).
 * The list below shows everything already ingested with a delete button.
 *
 * Future: Vimeo, Twitch, podcast RSS. For now the input is YouTube-only;
 * the backend rejects non-YouTube URLs with a 400.
 */
const POLL_MS = 4000;

export function VideoIngestPanel({
  projectId,
  onUploadingChange,
}: {
  projectId: string;
  /**
   * Notify the parent when a YouTube ingest is in flight. The project
   * page combines this with the photo-uploader signal so "Start chat"
   * stays locked until every artifact is settled — a YouTube download
   * can take 30+ seconds for audio extraction and we don't want the
   * agent to kick off ETL against a half-ingested artifact list.
   */
  onUploadingChange?: (uploading: boolean) => void;
}) {
  const [url, setUrl] = useState("");
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);

  useEffect(() => {
    onUploadingChange?.(adding);
  }, [adding, onUploadingChange]);

  const refresh = useCallback(async () => {
    try {
      const rows = await listArtifacts(projectId);
      setArtifacts(rows.filter((a) => a.kind === "audio"));
    } catch {
      // Non-fatal: the panel just stays at its last-known state.
    }
  }, [projectId]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  useEffect(() => {
    const id = setInterval(refresh, POLL_MS);
    return () => clearInterval(id);
  }, [refresh]);

  async function handleAdd() {
    if (!url.trim()) return;
    setAdding(true);
    setAddError(null);
    try {
      await ingestYoutube(projectId, url.trim());
      setUrl("");
      await refresh();
    } catch (e) {
      setAddError(e instanceof Error ? e.message : String(e));
    } finally {
      setAdding(false);
    }
  }

  async function handleDelete(id: string) {
    if (!confirm("Remove this ingested video? Audio + transcript will be deleted.")) return;
    try {
      await deleteArtifact(projectId, id);
      await refresh();
    } catch (e) {
      setAddError(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="space-y-3">
      <div className="rounded border border-zinc-800 bg-zinc-900 p-3">
        <label className="block">
          <span className="text-[10px] uppercase tracking-wider text-zinc-500">YouTube URL</span>
          <div className="mt-1 flex gap-2">
            <input
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") handleAdd();
              }}
              placeholder="https://www.youtube.com/watch?v=…"
              disabled={adding}
              className="block w-full rounded border border-zinc-800 bg-zinc-950 px-2 py-1 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500 focus:outline-none disabled:opacity-50"
            />
            <button
              onClick={handleAdd}
              disabled={adding || !url.trim()}
              className="rounded bg-emerald-500 px-3 py-1 text-[11px] font-medium text-zinc-950 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {adding ? "downloading…" : "+ add video"}
            </button>
          </div>
        </label>
        {addError && (
          <div className="mt-2 rounded border border-red-700 bg-red-950 px-2 py-1 font-mono text-[10px] text-red-300">
            {addError}
          </div>
        )}
        <p className="mt-2 text-[10px] text-zinc-500">
          The backend downloads the audio via yt-dlp (~10-60s depending on length). Video frames are
          not currently sampled — only the audio is transcribed.
        </p>
      </div>

      {artifacts.length > 0 && (
        <div>
          <div className="mb-2 text-[10px] uppercase tracking-wider text-zinc-500">
            {artifacts.length} loaded
          </div>
          <ul className="space-y-2">
            {artifacts.map((a) => (
              <VideoListItem key={a.id} artifact={a} onDelete={() => handleDelete(a.id)} />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function VideoListItem({ artifact, onDelete }: { artifact: Artifact; onDelete: () => void }) {
  const source = (artifact.source_jsonb ?? {}) as Record<string, unknown>;
  const title = typeof source.title === "string" ? source.title : null;
  const originalUrl = typeof source.original_url === "string" ? source.original_url : null;
  const provider = typeof source.provider === "string" ? source.provider : "audio";

  return (
    <li className="flex items-center justify-between rounded border border-zinc-800 bg-zinc-900 px-3 py-2">
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[9px] uppercase text-zinc-400">
            {provider}
          </span>
          <span className="truncate text-xs text-zinc-200">{title ?? "(no title)"}</span>
        </div>
        <div className="mt-1 truncate font-mono text-[10px] text-zinc-500">
          {originalUrl ? (
            <a
              href={originalUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="hover:text-zinc-300"
            >
              {originalUrl}
            </a>
          ) : (
            artifact.vfs_path
          )}
        </div>
      </div>
      <button
        onClick={onDelete}
        className="ml-3 flex-shrink-0 rounded border border-red-800 px-2 py-1 text-[10px] text-red-300 hover:border-red-600 hover:bg-red-950/40"
      >
        🗑
      </button>
    </li>
  );
}
