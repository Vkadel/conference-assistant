"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import {
  artifactContentUrl,
  deckBundleUrl,
  deckExportUrl,
  listArtifacts,
  listImageAnalyses,
  listSlides,
  updateSlide,
  slideRenderUrl,
  type Artifact,
  type ImageAnalysis,
  type Slide,
} from "../lib/api";

/**
 * Right-pane companion to ChatPane.
 *
 * While ETL is running, this pane shows a per-photo carousel — each
 * uploaded image is a small card with a spinner overlay until its
 * analysis lands. Once every photo is analyzed, the pane flips to a
 * slide grid showing the deck the agent is building.
 *
 * The chat pane on the left polls the same data and stays locked until
 * `etlComplete` here is true, so the two halves stay in sync.
 *
 * `refreshSignal` — bumped by the parent (e.g. when the agent finishes
 * a turn) to force a re-fetch outside the normal poll cadence.
 */
const POLL_MS = 3000;

export function SlideGrid({
  projectId,
  refreshSignal = 0,
}: {
  projectId: string;
  refreshSignal?: number;
}) {
  const [slides, setSlides] = useState<Slide[]>([]);
  const [photos, setPhotos] = useState<Artifact[]>([]);
  const [audios, setAudios] = useState<Artifact[]>([]);
  const [analyses, setAnalyses] = useState<ImageAnalysis[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [expandedSlideId, setExpandedSlideId] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [sl, arts, anns] = await Promise.all([
        listSlides(projectId),
        listArtifacts(projectId),
        listImageAnalyses(projectId),
      ]);
      setSlides(sl);
      setPhotos(arts.filter((a) => a.kind === "photo"));
      setAudios(arts.filter((a) => a.kind === "audio"));
      setAnalyses(anns);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [projectId]);

  useEffect(() => {
    refresh();
  }, [refresh, refreshSignal]);

  useEffect(() => {
    const id = setInterval(refresh, POLL_MS);
    return () => clearInterval(id);
  }, [refresh]);

  const totalPhotos = photos.length;
  const doneCount = analyses.length;
  const analyzedIds = new Set(analyses.map((a) => a.artifact_id));

  // Photos that tried-and-failed (retries exhausted server-side) carry a
  // marker on source_jsonb.analyze_failed_at. Treat them as "settled" for
  // the etlComplete computation so the UI doesn't sit at 99% forever when
  // a few photos legitimately can't be analyzed. The carousel will still
  // visually flag them (red border + retry hint) so they don't disappear
  // into the "done" count silently.
  const failedPhotoIds = new Set(
    photos
      .filter((p) => {
        const src = p.source_jsonb;
        return (
          src && typeof src === "object" && "analyze_failed_at" in src && src.analyze_failed_at
        );
      })
      .map((p) => p.id),
  );
  const settledPhotos = analyzedIds.size + failedPhotoIds.size;

  // Audio progress: transcripts live on the artifact's source_jsonb under
  // the `transcript` key (set by audio_transcription.py after Whisper
  // completes). No separate transcript table to poll.
  const totalAudios = audios.length;
  const transcribedAudioIds = new Set(
    audios
      .filter((a) => {
        const src = a.source_jsonb;
        return src && typeof src === "object" && "transcript" in src && src.transcript;
      })
      .map((a) => a.id),
  );
  const doneAudios = transcribedAudioIds.size;
  const hasArtifacts = totalPhotos > 0 || totalAudios > 0;
  const photosDone = totalPhotos === 0 || settledPhotos >= totalPhotos;
  const audiosDone = totalAudios === 0 || doneAudios >= totalAudios;
  const etlComplete = hasArtifacts && photosDone && audiosDone;
  const expandedSlide = useMemo(
    () => slides.find((s) => s.id === expandedSlideId) ?? null,
    [slides, expandedSlideId],
  );
  const expandedDisplayIndex = useMemo(
    () => (expandedSlideId ? slides.findIndex((s) => s.id === expandedSlideId) + 1 : 0),
    [slides, expandedSlideId],
  );

  return (
    <section className="flex h-full flex-col gap-3 overflow-hidden">
      {error && (
        <div className="rounded border border-red-700 bg-red-950 px-3 py-2 font-mono text-xs text-red-300">
          {error}
        </div>
      )}

      {etlComplete ? (
        <SlideListView
          projectId={projectId}
          slides={slides}
          totalPhotos={totalPhotos}
          onExpand={setExpandedSlideId}
        />
      ) : (
        <PhotoCarouselView
          projectId={projectId}
          photos={photos}
          analyzedIds={analyzedIds}
          failedIds={failedPhotoIds}
          doneCount={doneCount}
          total={totalPhotos}
          audios={audios}
          transcribedAudioIds={transcribedAudioIds}
        />
      )}

      {expandedSlide && (
        <SlideModal
          projectId={projectId}
          slides={slides}
          slide={expandedSlide}
          displayIndex={expandedDisplayIndex}
          onClose={() => setExpandedSlideId(null)}
          onNavigate={(direction) => {
            const idx = slides.findIndex((s) => s.id === expandedSlide.id);
            const next = direction === "next" ? idx + 1 : idx - 1;
            const target = slides[next];
            if (target) setExpandedSlideId(target.id);
          }}
        />
      )}
    </section>
  );
}

function PhotoCarouselView({
  projectId,
  photos,
  analyzedIds,
  failedIds,
  doneCount,
  total,
  audios,
  transcribedAudioIds,
}: {
  projectId: string;
  photos: Artifact[];
  analyzedIds: Set<string>;
  failedIds: Set<string>;
  doneCount: number;
  total: number;
  audios: Artifact[];
  transcribedAudioIds: Set<string>;
}) {
  if (total === 0 && audios.length === 0) {
    return (
      <div className="rounded border border-zinc-800 bg-zinc-900 px-4 py-10 text-center text-xs text-zinc-500">
        No photos or audio/video uploaded for this project.
      </div>
    );
  }
  const photoPct = total > 0 ? Math.round((doneCount / total) * 100) : 0;
  return (
    <>
      {audios.length > 0 && (
        <AudioProgressPanel audios={audios} transcribedIds={transcribedAudioIds} />
      )}

      {total > 0 && (
        <header className="rounded border border-amber-800/60 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
          <div className="flex items-center justify-between">
            <span>
              Analyzing photos — {doneCount} / {total} done
              {failedIds.size > 0 && (
                <span className="ml-2 text-red-300">· {failedIds.size} failed</span>
              )}
            </span>
            <span className="font-mono">{photoPct}%</span>
          </div>
          <div className="mt-2 h-1 w-full overflow-hidden rounded-full bg-amber-950">
            <div className="h-full bg-amber-500 transition-all" style={{ width: `${photoPct}%` }} />
          </div>
        </header>
      )}

      {/* min-h-0 is load-bearing: without it the flex-1 ul refuses to shrink
          below its content's intrinsic size, overflow-y-auto stops engaging,
          and the grid items can render in a degenerate single-row layout
          that looks like the thumbnails are stacked on top of each other. */}
      <ul className="grid min-h-0 flex-1 grid-cols-3 gap-1.5 overflow-y-auto auto-rows-max sm:grid-cols-4 md:grid-cols-5 lg:grid-cols-6 xl:grid-cols-8">
        {photos.map((p) => (
          <PhotoCard
            key={p.id}
            projectId={projectId}
            photo={p}
            analyzed={analyzedIds.has(p.id)}
            failed={failedIds.has(p.id)}
          />
        ))}
      </ul>
    </>
  );
}

function AudioProgressPanel({
  audios,
  transcribedIds,
}: {
  audios: Artifact[];
  transcribedIds: Set<string>;
}) {
  const total = audios.length;
  const done = transcribedIds.size;
  const pct = total > 0 ? Math.round((done / total) * 100) : 0;
  return (
    <section className="rounded border border-sky-800/60 bg-sky-950/30 px-3 py-2 text-xs text-sky-200">
      <div className="flex items-center justify-between">
        <span>
          Transcribing audio / video — {done} / {total} done
        </span>
        <span className="font-mono">{pct}%</span>
      </div>
      <div className="mt-2 h-1 w-full overflow-hidden rounded-full bg-sky-950">
        <div className="h-full bg-sky-500 transition-all" style={{ width: `${pct}%` }} />
      </div>
      <ul className="mt-2 space-y-0.5 font-mono text-[10px] text-sky-300/80">
        {audios.map((a) => {
          const ok = transcribedIds.has(a.id);
          const label = a.vfs_path.split("/").pop() ?? a.id.slice(0, 8);
          return (
            <li key={a.id} className="flex items-center gap-1.5">
              <span className={ok ? "text-emerald-400" : "text-sky-400"}>{ok ? "✓" : "…"}</span>
              <span className="truncate">{label}</span>
              {!ok && <span className="text-sky-500/70">transcribing</span>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function PhotoCard({
  projectId,
  photo,
  analyzed,
  failed,
}: {
  projectId: string;
  photo: Artifact;
  analyzed: boolean;
  failed?: boolean;
}) {
  const url = artifactContentUrl(projectId, photo.id);
  const errorMessage =
    failed && photo.source_jsonb && typeof photo.source_jsonb === "object"
      ? ((photo.source_jsonb as Record<string, unknown>).analyze_error as string | undefined)
      : undefined;
  const borderClass = analyzed
    ? "border-emerald-800/60"
    : failed
      ? "border-red-700/70"
      : "border-zinc-800";
  const opacityClass = analyzed ? "opacity-100" : failed ? "opacity-50" : "opacity-60";
  return (
    <li
      className={`relative aspect-[4/3] overflow-hidden rounded border ${borderClass} bg-zinc-900`}
      title={errorMessage}
    >
      <img
        src={url}
        alt={photo.id}
        className={`h-full w-full object-cover transition-opacity ${opacityClass}`}
      />
      {analyzed && (
        <span className="absolute right-1 top-1 rounded bg-emerald-600 px-1.5 py-0.5 text-[9px] font-medium text-zinc-50">
          ✓
        </span>
      )}
      {failed && !analyzed && (
        <span
          className="absolute right-1 top-1 rounded bg-red-600 px-1.5 py-0.5 text-[9px] font-medium text-zinc-50"
          title={errorMessage ?? "Analysis failed — retry from the chat."}
        >
          ✕
        </span>
      )}
      {!analyzed && !failed && (
        <span className="absolute inset-0 flex items-center justify-center bg-zinc-950/30">
          <Spinner />
        </span>
      )}
    </li>
  );
}

function Spinner() {
  return (
    <svg
      className="h-6 w-6 animate-spin text-amber-300"
      xmlns="http://www.w3.org/2000/svg"
      fill="none"
      viewBox="0 0 24 24"
    >
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z" />
    </svg>
  );
}

function SlideListView({
  projectId,
  slides,
  totalPhotos,
  onExpand,
}: {
  projectId: string;
  slides: Slide[];
  totalPhotos: number;
  onExpand: (slideId: string) => void;
}) {
  const hasSlides = slides.length > 0;
  return (
    <>
      <header className="flex flex-wrap items-center justify-between gap-2 rounded border border-emerald-800/60 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-300">
        <span>
          ✓ All {totalPhotos} photos analyzed — chat is open.{" "}
          {hasSlides && (
            <span className="text-emerald-400/80">
              · {slides.length} slide{slides.length === 1 ? "" : "s"} in deck
            </span>
          )}
        </span>
        {hasSlides ? (
          <div className="flex gap-1.5">
            <a
              href={deckBundleUrl(projectId)}
              download
              className="rounded bg-emerald-500 px-2 py-1 text-[11px] font-medium text-zinc-950 hover:bg-emerald-400"
              title={`Download ${slides.length} ${slides.length === 1 ? "slide" : "slides"} + per-photo analyses (metadata.json) as a zip. Source images aren't bundled — you already have them locally.`}
            >
              Download analyses (.zip)
            </a>
            <a
              href={deckExportUrl(projectId)}
              download
              className="rounded border border-emerald-700 px-2 py-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-950/60"
              title="Deck only — one self-contained HTML file"
            >
              .html only
            </a>
          </div>
        ) : (
          <span
            className="rounded border border-zinc-700 px-2 py-1 text-[11px] text-zinc-600"
            title="Add at least one slide to enable download"
          >
            Download bundle
          </span>
        )}
      </header>
      <div className="flex-1 overflow-y-auto">
        {slides.length === 0 ? (
          <div className="flex h-full items-center justify-center rounded border border-zinc-800 bg-zinc-900 px-4 py-10 text-center text-xs text-zinc-500">
            No slides yet. Ask the agent to build some (e.g.{" "}
            <span className="font-mono">&ldquo;give me a 5-slide skeleton&rdquo;</span>).
          </div>
        ) : (
          <ul className="grid grid-cols-1 gap-3">
            {slides.map((s, i) => (
              <SlideCard
                key={s.id}
                projectId={projectId}
                slide={s}
                displayIndex={i + 1}
                onExpand={onExpand}
              />
            ))}
          </ul>
        )}
      </div>
    </>
  );
}

function SlideCard({
  projectId,
  slide,
  displayIndex,
  onExpand,
}: {
  projectId: string;
  slide: Slide;
  displayIndex: number;
  onExpand: (slideId: string) => void;
}) {
  // Cache-bust on updated_at so the iframe reloads when the agent rewrites
  // the slide. Without this, the iframe keeps showing the old HTML even
  // after listSlides() returns a newer updated_at.
  const renderUrl = `${slideRenderUrl(projectId, slide.id)}?v=${encodeURIComponent(slide.updated_at)}`;
  return (
    <li className="overflow-hidden rounded-lg border border-zinc-800 bg-zinc-900">
      <header className="flex items-center justify-between border-b border-zinc-800 px-3 py-2 text-xs">
        <span className="font-mono text-zinc-500">#{displayIndex}</span>
        <span className="truncate font-medium text-zinc-200">{slide.title}</span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onExpand(slide.id)}
            className="rounded border border-zinc-700 px-2 py-0.5 text-[10px] font-medium text-zinc-300 hover:border-emerald-500 hover:text-emerald-300"
            aria-label={`Expand slide ${slide.title}`}
          >
            Expand
          </button>
          <span className="font-mono text-[10px] text-zinc-600">{slide.id.slice(0, 6)}</span>
        </div>
      </header>
      <iframe
        key={slide.updated_at}
        src={renderUrl}
        title={slide.title}
        sandbox=""
        className="block h-48 w-full bg-zinc-950"
      />
      <NotesEditor projectId={projectId} slide={slide} />
    </li>
  );
}

function NotesEditor({
  projectId,
  slide,
  variant = "compact",
}: {
  projectId: string;
  slide: Slide;
  variant?: "compact" | "large";
}) {
  const isLarge = variant === "large";
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(slide.notes ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Optimistic state: holds the just-saved value until the parent's
  // polling refresh (3s interval) catches up. Without this, the read
  // view shows stale `slide.notes` for up to one poll cycle after save
  // — looks like the save silently failed.
  const [pending, setPending] = useState<{ value: string | null; updatedAt: string } | null>(null);

  // Clear the optimistic value once the canonical slide reflects our
  // save (or a newer change from elsewhere).
  useEffect(() => {
    if (pending && slide.updated_at >= pending.updatedAt) {
      setPending(null);
    }
  }, [slide.updated_at, pending]);

  const canonicalNotes = pending ? pending.value : slide.notes;

  // Re-sync the draft when the canonical value changes and the user
  // isn't actively typing. Reading from `canonicalNotes` (not raw
  // `slide.notes`) so a follow-up edit picks up the just-saved value.
  useEffect(() => {
    if (!editing) setDraft(canonicalNotes ?? "");
  }, [canonicalNotes, editing]);

  async function save() {
    const next = draft.trim() === "" ? null : draft;
    if ((canonicalNotes ?? null) === next) {
      setEditing(false);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const updated = await updateSlide(projectId, slide.id, { notes: next });
      setPending({ value: next, updatedAt: updated.updated_at });
      setEditing(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  function cancel() {
    setDraft(canonicalNotes ?? "");
    setEditing(false);
  }

  if (!editing) {
    if (isLarge) {
      return (
        <button
          type="button"
          onClick={() => setEditing(true)}
          className="w-full text-left text-base leading-relaxed text-zinc-200 hover:text-zinc-100"
          title="Click to edit speaker notes"
        >
          {canonicalNotes ? (
            <p className="whitespace-pre-wrap">{canonicalNotes}</p>
          ) : (
            <p className="italic text-zinc-500">No notes for this slide. Click to add some.</p>
          )}
          <span className="mt-3 inline-block text-[10px] uppercase tracking-wide text-zinc-600">
            click to edit · ⌘/Ctrl+Enter to save
          </span>
        </button>
      );
    }
    return (
      <button
        type="button"
        onClick={() => setEditing(true)}
        className="block w-full border-t border-zinc-800 px-3 py-2 text-left text-[11px] italic text-zinc-400 hover:bg-zinc-950/60 hover:text-zinc-200"
        title="Click to edit speaker notes"
      >
        {canonicalNotes ? (
          canonicalNotes
        ) : (
          <span className="text-zinc-600">+ add speaker notes</span>
        )}
      </button>
    );
  }

  return (
    <div className={isLarge ? "" : "border-t border-zinc-800 px-3 py-2"}>
      <textarea
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            cancel();
          } else if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            void save();
          }
        }}
        rows={isLarge ? 8 : 3}
        autoFocus
        placeholder="What does the presenter say when they reach this slide?"
        className={
          isLarge
            ? "block w-full resize-y rounded border border-zinc-700 bg-zinc-950 px-3 py-2 text-base leading-relaxed text-zinc-100 placeholder:text-zinc-500 focus:border-emerald-600 focus:outline-none"
            : "block w-full resize-y rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-200 placeholder:text-zinc-600 focus:border-emerald-600 focus:outline-none"
        }
      />
      <div
        className={`mt-2 flex items-center justify-between gap-2 ${
          isLarge ? "text-[11px] text-zinc-500" : "text-[10px] text-zinc-600"
        }`}
      >
        <span>Esc cancel · ⌘/Ctrl+Enter save · empty clears</span>
        <div className="flex gap-1.5">
          <button
            type="button"
            onClick={cancel}
            disabled={saving}
            className="rounded border border-zinc-700 px-2 py-0.5 text-zinc-300 hover:border-zinc-500 disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={save}
            disabled={saving}
            className="rounded border border-emerald-700 bg-emerald-950/40 px-2 py-0.5 text-emerald-300 hover:border-emerald-500 disabled:opacity-50"
          >
            {saving ? "Saving…" : "Save"}
          </button>
        </div>
      </div>
      {error && (
        <p className={`mt-1 ${isLarge ? "text-[11px]" : "text-[10px]"} text-red-400`}>{error}</p>
      )}
    </div>
  );
}

function SlideModal({
  projectId,
  slides,
  slide,
  displayIndex,
  onClose,
  onNavigate,
}: {
  projectId: string;
  slides: Slide[];
  slide: Slide;
  displayIndex: number;
  onClose: () => void;
  onNavigate: (direction: "prev" | "next") => void;
}) {
  const [presenterMode, setPresenterMode] = useState(false);
  const idx = slides.findIndex((s) => s.id === slide.id);
  const hasPrev = idx > 0;
  const hasNext = idx >= 0 && idx < slides.length - 1;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // Don't hijack typing in the notes editor (or any other input/textarea
      // we might add to the modal later). Esc still closes from anywhere
      // because the user expects it to.
      const tag =
        e.target && (e.target as HTMLElement).tagName
          ? (e.target as HTMLElement).tagName.toUpperCase()
          : "";
      const isTyping = tag === "INPUT" || tag === "TEXTAREA";
      if (e.key === "Escape") onClose();
      else if (!isTyping && (e.key === "p" || e.key === "P")) setPresenterMode((v) => !v);
      else if (!isTyping && e.key === "ArrowLeft" && hasPrev) onNavigate("prev");
      else if (!isTyping && (e.key === "ArrowRight" || e.key === " ") && hasNext) {
        e.preventDefault();
        onNavigate("next");
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose, onNavigate, hasPrev, hasNext]);

  const renderUrl = `${slideRenderUrl(projectId, slide.id)}?v=${encodeURIComponent(slide.updated_at)}`;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Slide ${slide.title}`}
      className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/85 p-6"
      onClick={onClose}
    >
      <div
        className="flex h-full max-h-[95vh] w-full max-w-[95vw] flex-col overflow-hidden rounded-lg border border-zinc-800 bg-zinc-900 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-center justify-between border-b border-zinc-800 px-4 py-2 text-xs">
          <div className="flex items-center gap-2">
            <span className="font-mono text-zinc-500">
              #{displayIndex} of {slides.length}
            </span>
            <span className="font-medium text-zinc-200">{slide.title}</span>
            <span className="font-mono text-[10px] text-zinc-600">{slide.id.slice(0, 8)}</span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onNavigate("prev")}
              disabled={!hasPrev}
              className="rounded border border-zinc-700 px-2 py-0.5 text-[11px] text-zinc-300 hover:border-zinc-500 hover:text-zinc-100 disabled:cursor-not-allowed disabled:opacity-40"
              aria-label="Previous slide"
              title="←"
            >
              ‹
            </button>
            <button
              type="button"
              onClick={() => onNavigate("next")}
              disabled={!hasNext}
              className="rounded border border-zinc-700 px-2 py-0.5 text-[11px] text-zinc-300 hover:border-zinc-500 hover:text-zinc-100 disabled:cursor-not-allowed disabled:opacity-40"
              aria-label="Next slide"
              title="→ / space"
            >
              ›
            </button>
            <button
              type="button"
              onClick={() => setPresenterMode((v) => !v)}
              className={`rounded border px-2 py-0.5 text-[11px] ${
                presenterMode
                  ? "border-emerald-500 bg-emerald-950/40 text-emerald-300"
                  : "border-zinc-700 text-zinc-300 hover:border-zinc-500 hover:text-zinc-100"
              }`}
              title="Toggle presenter mode (P)"
              aria-pressed={presenterMode}
            >
              Presenter (P)
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded border border-zinc-700 px-2 py-0.5 text-[11px] text-zinc-300 hover:border-zinc-500 hover:text-zinc-100"
              aria-label="Close expanded slide"
            >
              Close (Esc)
            </button>
          </div>
        </header>
        {presenterMode ? (
          <div className="grid h-full min-h-0 flex-1 grid-cols-[3fr_2fr]">
            <iframe
              key={slide.updated_at}
              src={renderUrl}
              title={slide.title}
              sandbox=""
              className="block h-full w-full bg-zinc-950"
            />
            <aside className="flex flex-col overflow-y-auto border-l border-zinc-800 bg-zinc-950/60 p-6">
              <h2 className="mb-3 text-xs font-semibold uppercase tracking-wide text-emerald-400">
                Speaker Notes
              </h2>
              {/* key={slide.id} forces remount on Prev/Next so optimistic
                  `pending` and `editing` state don't leak from the previous
                  slide and overwrite the new slide's notes view. */}
              <NotesEditor key={slide.id} projectId={projectId} slide={slide} variant="large" />
              <div className="mt-auto pt-4 text-[10px] text-zinc-600">
                ← prev · → / space next · P toggle · Esc close
              </div>
            </aside>
          </div>
        ) : (
          <>
            <iframe
              key={slide.updated_at}
              src={renderUrl}
              title={slide.title}
              sandbox=""
              className="block h-full w-full flex-1 bg-zinc-950"
            />
            <NotesEditor key={slide.id} projectId={projectId} slide={slide} />
          </>
        )}
      </div>
    </div>
  );
}
