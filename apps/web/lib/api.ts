/** Typed wrapper around the Confitt FastAPI backend. */

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// ─── Public config (frontend-visible settings from /api/config) ─────────

export type PublicConfig = {
  max_photos_per_project: number;
};

export async function getPublicConfig(baseUrl: string = API_BASE): Promise<PublicConfig> {
  const r = await fetch(`${baseUrl}/api/config`);
  if (!r.ok) throw new Error(`GET config ${r.status}: ${await r.text()}`);
  return (await r.json()) as PublicConfig;
}

// ─── Types (mirror the Pydantic schemas in apps/api/src/confitt_api/schemas) ─

export type Health = {
  status: "ok" | "degraded";
  db: "ok" | "unreachable";
};

export type Project = {
  id: string;
  name: string;
  year: number;
  dates_start: string; // YYYY-MM-DD
  dates_end: string;
  audience_profile: string;
  created_at: string; // ISO-8601
};

export type ProjectCreate = {
  name: string;
  year: number;
  dates_start: string;
  dates_end: string;
  audience_profile: string;
};

export type Artifact = {
  id: string;
  project_id: string;
  kind: string;
  vfs_path: string;
  mime: string;
  sha256: string;
  byte_size: number;
  source_jsonb?: Record<string, unknown> | null;
  created_at: string;
};

export type Run = {
  id: string;
  project_id: string;
  langgraph_thread_id: string;
  status: "pending" | "running" | "succeeded" | "failed" | "cancelled";
  started_at: string;
};

export type ThemeCandidate = {
  claim: string;
  evidence_refs: string[];
  confidence: number;
};

export type InterruptPayload = {
  interrupt_id: string;
  kind: string;
  payload: unknown;
};

export type ResumeRequest = {
  interrupt_id: string;
  response: {
    accepted: number[];
    rejected: number[];
    edited: Record<string, string>;
  };
};

// ─── Calls ────────────────────────────────────────────────────────────────

export async function fetchHealth(baseUrl: string = API_BASE): Promise<Health> {
  const response = await fetch(`${baseUrl}/healthz`);
  if (!response.ok) throw new Error(`/healthz returned ${response.status}`);
  return (await response.json()) as Health;
}

export async function createProject(
  payload: ProjectCreate,
  baseUrl: string = API_BASE,
): Promise<Project> {
  const response = await fetch(`${baseUrl}/api/projects`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`POST /api/projects ${response.status}: ${detail}`);
  }
  return (await response.json()) as Project;
}

export async function getProject(id: string, baseUrl: string = API_BASE): Promise<Project> {
  const response = await fetch(`${baseUrl}/api/projects/${id}`);
  if (!response.ok) throw new Error(`GET /api/projects/${id} ${response.status}`);
  return (await response.json()) as Project;
}

export async function listArtifacts(
  projectId: string,
  baseUrl: string = API_BASE,
): Promise<Artifact[]> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/artifacts`);
  if (!r.ok) throw new Error(`GET artifacts ${r.status}: ${await r.text()}`);
  return (await r.json()) as Artifact[];
}

export async function deleteArtifact(
  projectId: string,
  artifactId: string,
  baseUrl: string = API_BASE,
): Promise<void> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/artifacts/${artifactId}`, {
    method: "DELETE",
  });
  if (!r.ok) throw new Error(`DELETE artifact ${r.status}: ${await r.text()}`);
}

export async function uploadArtifact(
  projectId: string,
  file: File,
  baseUrl: string = API_BASE,
): Promise<Artifact[]> {
  const form = new FormData();
  form.append("file", file);
  const response = await fetch(`${baseUrl}/api/projects/${projectId}/artifacts`, {
    method: "POST",
    body: form,
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`POST artifacts ${response.status}: ${detail}`);
  }
  return (await response.json()) as Artifact[];
}

export async function ingestYoutube(
  projectId: string,
  url: string,
  baseUrl: string = API_BASE,
): Promise<Artifact> {
  const response = await fetch(`${baseUrl}/api/projects/${projectId}/ingest_youtube`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ url }),
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`POST ingest_youtube ${response.status}: ${detail}`);
  }
  return (await response.json()) as Artifact;
}

export async function ingestLocalPath(
  projectId: string,
  path: string,
  opts: { stride?: number; limit?: number } = {},
  baseUrl: string = API_BASE,
): Promise<Artifact[]> {
  const body: Record<string, unknown> = { path };
  if (typeof opts.stride === "number" && opts.stride > 1) body.stride = opts.stride;
  if (typeof opts.limit === "number" && opts.limit > 0) body.limit = opts.limit;
  const response = await fetch(`${baseUrl}/api/projects/${projectId}/ingest_local_path`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`POST ingest_local_path ${response.status}: ${detail}`);
  }
  return (await response.json()) as Artifact[];
}

export async function createRun(projectId: string, baseUrl: string = API_BASE): Promise<Run> {
  const response = await fetch(`${baseUrl}/api/projects/${projectId}/runs`, { method: "POST" });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`POST /runs ${response.status}: ${detail}`);
  }
  return (await response.json()) as Run;
}

export async function cancelRun(
  projectId: string,
  runId: string,
  baseUrl: string = API_BASE,
): Promise<void> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/runs/${runId}/cancel`, {
    method: "POST",
  });
  if (!r.ok) {
    // 409 = run already terminal (succeeded/failed/cancelled). Treat as a
    // soft success — the user-visible outcome (no longer running) holds.
    if (r.status === 409) return;
    throw new Error(`POST cancel ${r.status}: ${await r.text()}`);
  }
}

// SSE-returning calls: see ./sse.ts for the stream consumer.

export function runEventsUrl(projectId: string, runId: string, baseUrl: string = API_BASE): string {
  return `${baseUrl}/api/projects/${projectId}/runs/${runId}/events`;
}

export function runResumeUrl(projectId: string, runId: string, baseUrl: string = API_BASE): string {
  return `${baseUrl}/api/projects/${projectId}/runs/${runId}/resume`;
}

export function runDeckUrl(
  projectId: string,
  runId: string,
  options: { download?: boolean } = {},
  baseUrl: string = API_BASE,
): string {
  const base = `${baseUrl}/api/projects/${projectId}/runs/${runId}/deck`;
  return options.download ? `${base}?download=true` : base;
}

// ─── Image analyses (Phase 1 of three-phase pipeline) ────────────────────

export type ChartOrDiagram = {
  kind: string;
  description: string;
  key_data_points: string[];
};

export type ImageAnalysis = {
  id: string;
  project_id: string;
  artifact_id: string;
  run_id: string | null;
  attempt_number: number;
  raw_text: string;
  caption: string | null;
  bullets: string[];
  layout: string;
  visual_summary: string;
  chart_or_diagram: ChartOrDiagram | null;
  emphasis: string[];
  confidence_low_high: boolean;
  user_correction_hint: string | null;
  user_notes: string | null;
  reviewed_at: string | null;
  superseded_by: string | null;
  created_at: string;
  updated_at: string;
};

export type ImageAnalysisEdit = {
  raw_text?: string;
  caption?: string | null;
  bullets?: string[];
  layout?: string;
  visual_summary?: string;
  chart_or_diagram?: ChartOrDiagram | null;
  emphasis?: string[];
  user_notes?: string | null;
};

export async function listImageAnalyses(
  projectId: string,
  baseUrl: string = API_BASE,
): Promise<ImageAnalysis[]> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/image_analyses`);
  if (!r.ok) throw new Error(`GET image_analyses ${r.status}: ${await r.text()}`);
  return (await r.json()) as ImageAnalysis[];
}

export async function editImageAnalysis(
  projectId: string,
  analysisId: string,
  payload: ImageAnalysisEdit,
  baseUrl: string = API_BASE,
): Promise<ImageAnalysis> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/image_analyses/${analysisId}`, {
    method: "PATCH",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(`PATCH image_analysis ${r.status}: ${await r.text()}`);
  return (await r.json()) as ImageAnalysis;
}

export async function redoImageAnalysis(
  projectId: string,
  analysisId: string,
  hint: string | null,
  baseUrl: string = API_BASE,
): Promise<ImageAnalysis> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/image_analyses/${analysisId}/redo`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ hint }),
  });
  if (!r.ok) throw new Error(`POST redo ${r.status}: ${await r.text()}`);
  return (await r.json()) as ImageAnalysis;
}

export async function analyzeArtifact(
  projectId: string,
  artifactId: string,
  baseUrl: string = API_BASE,
): Promise<ImageAnalysis> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/artifacts/${artifactId}/analyze`, {
    method: "POST",
  });
  if (!r.ok) throw new Error(`POST analyze ${r.status}: ${await r.text()}`);
  return (await r.json()) as ImageAnalysis;
}

export function artifactContentUrl(
  projectId: string,
  artifactId: string,
  baseUrl: string = API_BASE,
): string {
  return `${baseUrl}/api/projects/${projectId}/artifacts/${artifactId}/content`;
}

// ─── Admin scoring (PR9) ──────────────────────────────────────────────────

export type RubricScores = {
  non_obvious: number;
  synthesizing: number;
  specific: number;
  audience_relevant: number;
  actionable: number;
};

export type QualityLabel = {
  id: string;
  run_id: string;
  theme_index: number;
  theme_claim: string;
  source: string; // "expert:vir" | "llm_judge:v0"
  would_use: boolean | null;
  whats_missing: string | null;
  rubric_jsonb: Partial<RubricScores> | null;
  created_at: string;
};

export type ThemeForScoring = {
  index: number;
  claim: string;
  evidence_refs: string[];
  confidence: number | null;
};

export type ScoreData = {
  run_id: string;
  project_id: string;
  audience_profile: string;
  themes: ThemeForScoring[];
  labels: QualityLabel[];
};

export type TrajectoryEvent = {
  seq: number;
  ts: string;
  kind: string;
  source: string;
  summary: string;
  payload_jsonb: Record<string, unknown>;
};

export type LabelSubmit = {
  theme_index: number;
  would_use: boolean;
  whats_missing?: string | null;
  rubric?: RubricScores | null;
};

export async function getScoreData(runId: string, baseUrl: string = API_BASE): Promise<ScoreData> {
  const r = await fetch(`${baseUrl}/api/admin/runs/${runId}/score-data`);
  if (!r.ok) throw new Error(`GET score-data ${r.status}: ${await r.text()}`);
  return (await r.json()) as ScoreData;
}

export async function submitLabel(
  runId: string,
  payload: LabelSubmit,
  baseUrl: string = API_BASE,
): Promise<QualityLabel> {
  const r = await fetch(`${baseUrl}/api/admin/runs/${runId}/labels`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(`POST label ${r.status}: ${await r.text()}`);
  return (await r.json()) as QualityLabel;
}

export async function runJudge(runId: string, baseUrl: string = API_BASE): Promise<QualityLabel[]> {
  const r = await fetch(`${baseUrl}/api/admin/runs/${runId}/judge`, { method: "POST" });
  if (!r.ok) throw new Error(`POST judge ${r.status}: ${await r.text()}`);
  return (await r.json()) as QualityLabel[];
}

export async function getTrajectory(
  runId: string,
  opts: { since?: number } = {},
  baseUrl: string = API_BASE,
): Promise<TrajectoryEvent[]> {
  const qs = typeof opts.since === "number" ? `?since=${opts.since}` : "";
  const r = await fetch(`${baseUrl}/api/admin/runs/${runId}/trajectory${qs}`);
  if (!r.ok) throw new Error(`GET trajectory ${r.status}: ${await r.text()}`);
  return (await r.json()) as TrajectoryEvent[];
}

// ─── REST-polling run control (parallel to the SSE endpoints) ─────────────

export type RunDetail = {
  id: string;
  project_id: string;
  langgraph_thread_id: string;
  status: "pending" | "running" | "succeeded" | "failed" | "cancelled" | "paused";
  started_at: string;
};

export async function getRun(
  projectId: string,
  runId: string,
  baseUrl: string = API_BASE,
): Promise<RunDetail> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/runs/${runId}`);
  if (!r.ok) throw new Error(`GET run ${r.status}: ${await r.text()}`);
  return (await r.json()) as RunDetail;
}

export async function startRunAsync(
  projectId: string,
  runId: string,
  baseUrl: string = API_BASE,
): Promise<{ ok: boolean; run_id: string; langgraph_run_id: string }> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/runs/${runId}/start`, {
    method: "POST",
  });
  if (!r.ok) throw new Error(`POST start ${r.status}: ${await r.text()}`);
  return (await r.json()) as { ok: boolean; run_id: string; langgraph_run_id: string };
}

export async function resumeRunAsync(
  projectId: string,
  runId: string,
  body: {
    interrupt_id: string;
    response: { accepted: number[]; rejected: number[]; edited: Record<string, string> };
  },
  baseUrl: string = API_BASE,
): Promise<{ ok: boolean; run_id: string; langgraph_run_id: string }> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/runs/${runId}/resume-async`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`POST resume-async ${r.status}: ${await r.text()}`);
  return (await r.json()) as { ok: boolean; run_id: string; langgraph_run_id: string };
}

export async function sendChatMessageAsync(
  projectId: string,
  runId: string,
  content: string,
  baseUrl: string = API_BASE,
): Promise<{ ok: boolean; run_id: string; langgraph_run_id: string }> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/runs/${runId}/messages-async`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ content }),
  });
  if (!r.ok) throw new Error(`POST messages-async ${r.status}: ${await r.text()}`);
  return (await r.json()) as { ok: boolean; run_id: string; langgraph_run_id: string };
}

// ─── Slides (chat-driven deck authoring) ─────────────────────────────────

export type Slide = {
  id: string;
  project_id: string;
  position: number;
  vfs_path: string;
  title: string;
  notes: string | null;
  created_at: string;
  updated_at: string;
};

export type SlideWithContent = Slide & {
  html_content: string;
};

export async function listSlides(projectId: string, baseUrl: string = API_BASE): Promise<Slide[]> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/slides`);
  if (!r.ok) throw new Error(`GET slides ${r.status}: ${await r.text()}`);
  return (await r.json()) as Slide[];
}

export async function getSlideContent(
  projectId: string,
  slideId: string,
  baseUrl: string = API_BASE,
): Promise<SlideWithContent> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/slides/${slideId}`);
  if (!r.ok) throw new Error(`GET slide ${r.status}: ${await r.text()}`);
  return (await r.json()) as SlideWithContent;
}

export function slideRenderUrl(
  projectId: string,
  slideId: string,
  baseUrl: string = API_BASE,
): string {
  return `${baseUrl}/api/projects/${projectId}/slides/${slideId}/render`;
}

export async function updateSlide(
  projectId: string,
  slideId: string,
  patch: { title?: string; notes?: string | null; html_content?: string; position?: number },
  baseUrl: string = API_BASE,
): Promise<Slide> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/slides/${slideId}`, {
    method: "PATCH",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(patch),
  });
  if (!r.ok) throw new Error(`PATCH slide ${r.status}: ${await r.text()}`);
  return (await r.json()) as Slide;
}

/** URL for the standalone navigable deck export (single HTML file).
 *
 * `download=true` (default) sets Content-Disposition: attachment so a browser
 * anchor with `download` saves to disk. Pass `download=false` to preview the
 * deck inline in a new tab.
 */
export function deckExportUrl(
  projectId: string,
  opts: { download?: boolean } = {},
  baseUrl: string = API_BASE,
): string {
  const download = opts.download ?? true;
  return `${baseUrl}/api/projects/${projectId}/decks/export?download=${download}`;
}

/** URL for the zip bundle: deck.html + slides/ + images/ + metadata.json.
 *
 * Heavier than `deckExportUrl` (includes source JPEGs) but lets the user
 * reuse the corpus + analyses without re-running OCR. See the bundle's
 * README.md for the schema.
 */
export function deckBundleUrl(projectId: string, baseUrl: string = API_BASE): string {
  return `${baseUrl}/api/projects/${projectId}/decks/export.zip`;
}

export async function reorderSlides(
  projectId: string,
  slideIds: string[],
  baseUrl: string = API_BASE,
): Promise<Slide[]> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/slides/reorder`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ slide_ids: slideIds }),
  });
  if (!r.ok) throw new Error(`POST reorder ${r.status}: ${await r.text()}`);
  return (await r.json()) as Slide[];
}

// ─── Chat (continuing the LangGraph thread) ──────────────────────────────

export function runChatMessageUrl(
  projectId: string,
  runId: string,
  baseUrl: string = API_BASE,
): string {
  return `${baseUrl}/api/projects/${projectId}/runs/${runId}/messages`;
}

// ─── Runs (list, for resume-or-start decision on the project page) ───────

export type RunSummary = {
  id: string;
  project_id: string;
  status: string; // pending | running | succeeded | failed | cancelled
  started_at: string;
  finished_at: string | null;
};

export async function listRuns(
  projectId: string,
  baseUrl: string = API_BASE,
): Promise<RunSummary[]> {
  const r = await fetch(`${baseUrl}/api/projects/${projectId}/runs`);
  if (!r.ok) throw new Error(`GET runs ${r.status}: ${await r.text()}`);
  return (await r.json()) as RunSummary[];
}
