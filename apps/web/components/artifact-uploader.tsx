"use client";

import { useState } from "react";

import { ingestLocalPath, uploadArtifact, type Artifact } from "../lib/api";

export function ArtifactUploader({ projectId }: { projectId: string }) {
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [localPath, setLocalPath] = useState("");

  async function handleFiles(files: FileList | null) {
    if (!files || files.length === 0) return;
    setUploading(true);
    setError(null);
    try {
      const uploaded: Artifact[] = [];
      for (const file of Array.from(files)) {
        uploaded.push(await uploadArtifact(projectId, file));
      }
      setArtifacts((prev) => [...prev, ...uploaded]);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setUploading(false);
    }
  }

  async function handleLocalPath() {
    if (!localPath.trim()) return;
    setUploading(true);
    setError(null);
    try {
      const added = await ingestLocalPath(projectId, localPath.trim());
      setArtifacts((prev) => [...prev, ...added]);
      setLocalPath("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="space-y-4">
      <DropZone onDrop={handleFiles} uploading={uploading} />

      <div className="text-xs text-zinc-500">— or —</div>

      <div className="flex gap-2">
        <input
          type="text"
          value={localPath}
          onChange={(e) => setLocalPath(e.target.value)}
          placeholder="~/Pictures/NeurIPS-2026"
          className="flex-1 rounded border border-zinc-800 bg-zinc-900 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500 focus:outline-none"
        />
        <button
          onClick={handleLocalPath}
          disabled={uploading || !localPath.trim()}
          className="rounded border border-zinc-700 bg-zinc-900 px-4 py-2 text-sm text-zinc-300 hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-50"
        >
          Ingest path
        </button>
      </div>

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
            {artifacts.map((a) => (
              <li key={a.id} className="truncate">
                · {a.vfs_path.split("/").pop()} ({Math.round(a.byte_size / 1024)} KB)
              </li>
            ))}
          </ul>
        </div>
      )}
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
        accept="image/jpeg,image/png,image/heic,image/heif,.heic,.heif,.jpg,.jpeg,.png"
        onChange={(e) => onDrop(e.currentTarget.files)}
        className="hidden"
      />
      {uploading
        ? "uploading…"
        : "drop slide photos here (HEIC is auto-converted) — or click to pick"}
    </label>
  );
}
