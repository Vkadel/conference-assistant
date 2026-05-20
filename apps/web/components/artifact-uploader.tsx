"use client";

import { useEffect, useState } from "react";

import {
  getPublicConfig,
  ingestLocalPath,
  listArtifacts,
  uploadArtifact,
  type Artifact,
} from "../lib/api";

export function ArtifactUploader({
  projectId,
  onUploadingChange,
}: {
  projectId: string;
  /**
   * Notify the parent page whenever an upload starts or finishes — used by
   * the project page to disable the "start chat" button while artifacts
   * are mid-flight (so the agent doesn't kick off ETL against a partial
   * artifact list).
   */
  onUploadingChange?: (uploading: boolean) => void;
}) {
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [localPath, setLocalPath] = useState("");
  // Stride sampling for local-path ingest. 1 = take every photo. Higher values
  // let users point at a 343-photo conference dir and get a representative
  // sample (e.g. stride=7 → 49 photos spread temporally).
  const [strideStr, setStrideStr] = useState("1");
  // Cap fetched from the backend once on mount; null while loading or if
  // the request failed (uploader degrades gracefully — backend still
  // enforces with a 400 surface).
  const [photoCap, setPhotoCap] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    getPublicConfig()
      .then((c) => {
        if (!cancelled) setPhotoCap(c.max_photos_per_project);
      })
      .catch(() => {
        /* swallow — backend enforcement is the source of truth */
      });
    // Seed `artifacts` with anything already attached to this project so a
    // page reload doesn't show "0 / 50" when the project actually has 47.
    listArtifacts(projectId)
      .then((rows) => {
        if (!cancelled) setArtifacts(rows);
      })
      .catch(() => {
        /* swallow — counter degrades to in-session count */
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  useEffect(() => {
    onUploadingChange?.(uploading);
  }, [uploading, onUploadingChange]);

  async function handleFiles(files: FileList | null) {
    if (!files || files.length === 0) return;
    setUploading(true);
    setError(null);
    try {
      const uploaded: Artifact[] = [];
      for (const file of Array.from(files)) {
        const rows = await uploadArtifact(projectId, file);
        uploaded.push(...rows);
      }
      setArtifacts((prev) => [...prev, ...uploaded]);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setUploading(false);
    }
  }

  async function handleLocalPath() {
    const trimmed = localPath.trim();
    if (!trimmed) return;
    if (/^https?:\/\//i.test(trimmed)) {
      setError(
        'That looks like a URL. Paste YouTube links into the "Add public videos" section below.',
      );
      return;
    }
    const stride = Math.max(1, parseInt(strideStr, 10) || 1);
    setUploading(true);
    setError(null);
    try {
      const added = await ingestLocalPath(projectId, trimmed, { stride });
      setArtifacts((prev) => [...prev, ...added]);
      setLocalPath("");
      setStrideStr("1");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setUploading(false);
    }
  }

  const photoCount = artifacts.filter((a) => a.kind === "photo").length;

  return (
    <div className="space-y-4">
      <DropZone onDrop={handleFiles} uploading={uploading} />

      {photoCap !== null && <PhotoCapBadge count={photoCount} cap={photoCap} />}

      <p className="text-[11px] leading-relaxed text-zinc-500">
        Images: JPG · PNG · HEIC (auto-converted to JPG, downscaled to ≤1568 px). Videos: MP4 · MOV
        · M4V · WebM (audio extracted for transcription). Drop files above or paste a local folder
        path below to ingest both in one step.
      </p>

      <div className="flex gap-2">
        <input
          type="text"
          value={localPath}
          onChange={(e) => setLocalPath(e.target.value)}
          placeholder="~/Pictures/NeurIPS-2026"
          className="flex-1 rounded border border-zinc-800 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500 focus:outline-none"
        />
        <div className="flex flex-col">
          <input
            type="number"
            min={1}
            step={1}
            value={strideStr}
            onChange={(e) => setStrideStr(e.target.value)}
            title="Take every Nth photo from the directory. 1 = all photos, 7 = every 7th, etc. Videos are always ingested in full."
            placeholder="stride"
            className="w-20 rounded border border-zinc-800 bg-zinc-900 px-2 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500 focus:outline-none"
          />
          <span className="mt-0.5 text-[9px] leading-tight text-zinc-600">stride</span>
        </div>
        <button
          onClick={handleLocalPath}
          disabled={uploading || !localPath.trim()}
          className="rounded border border-zinc-700 bg-zinc-900 px-4 py-2 text-sm text-zinc-300 hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-50"
        >
          Ingest path
        </button>
      </div>
      <p className="-mt-2 text-[11px] leading-relaxed text-zinc-600">
        <strong className="text-zinc-500">stride</strong>: take every Nth photo (1 = all, 7 = ~50 of
        343 across the conference). Videos in the directory are always ingested in full and get
        audio extracted for transcription.
      </p>

      {error && (
        <div className="rounded border border-red-700 bg-red-950 px-3 py-2 font-mono text-xs text-red-300">
          {error}
        </div>
      )}

      {artifacts.length > 0 && (
        <div className="rounded border border-zinc-800 bg-zinc-900 p-3">
          <div className="text-xs uppercase tracking-wider text-zinc-500">
            Uploaded ({artifacts.length})
          </div>
          <ul className="mt-2 space-y-1 font-mono text-xs text-zinc-400">
            {artifacts.map((a) => {
              const kindGlyph = a.kind === "audio" ? "♪" : a.kind === "video" ? "▶" : "·";
              return (
                <li key={a.id} className="truncate">
                  {kindGlyph} {a.vfs_path.split("/").pop()} ({Math.round(a.byte_size / 1024)} KB)
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}

function PhotoCapBadge({ count, cap }: { count: number; cap: number }) {
  // Threshold by *absolute remaining headroom* rather than percentage —
  // a percentage trigger (e.g. ≥80%) misfires when the cap is bumped
  // for batch tests (cap=400 would amber-warn at 320 photos despite
  // 80 photos of headroom). The warning is about wall-collision risk:
  // <5 photos left means the next drag could overflow; >25 means the
  // user has plenty of room regardless of the cap's absolute size.
  const remaining = Math.max(0, cap - count);
  const at = count >= cap;
  const high = !at && remaining <= 5;
  const mid = !at && !high && remaining <= 25 && count > 0;

  const tone = at
    ? "border-red-700 bg-red-950/40 text-red-200"
    : high
      ? "border-amber-700 bg-amber-950/40 text-amber-200"
      : "border-zinc-800 bg-zinc-950 text-zinc-400";

  const message = at
    ? `Photo cap reached (${count}/${cap}). Delete some to make room, or start a new project.`
    : high
      ? `Approaching the photo cap — ${remaining} left of ${cap}.`
      : mid
        ? `${count} / ${cap} photos uploaded.`
        : `Up to ${cap} photos per project.`;

  return (
    <div
      className={`flex items-center justify-between rounded border px-3 py-1.5 text-[11px] ${tone}`}
    >
      <span>{message}</span>
      <span className="font-mono text-[10px] opacity-70">
        {count} / {cap}
      </span>
    </div>
  );
}

function DropZone({
  onDrop,
  uploading,
}: {
  onDrop: (files: FileList | null) => void;
  uploading: boolean;
}) {
  const [dragging, setDragging] = useState(false);
  return (
    <label
      onDragEnter={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        onDrop(e.dataTransfer.files);
      }}
      className={`block cursor-pointer rounded border-2 border-dashed px-6 py-12 text-center text-sm transition ${
        dragging
          ? "border-emerald-500 bg-emerald-950/30 text-emerald-300"
          : "border-zinc-800 bg-zinc-950 text-zinc-500 hover:border-zinc-700"
      }`}
    >
      <input
        type="file"
        multiple
        accept="image/jpeg,image/png,image/heic,image/heif,.heic,.heif,.jpg,.jpeg,.png,.mp4,.mov,.m4v,.webm"
        onChange={(e) => onDrop(e.currentTarget.files)}
        className="hidden"
      />
      {uploading ? "uploading…" : "Drop images or videos here, or click to browse"}
    </label>
  );
}
