/** Typed wrapper around the Confitt FastAPI backend. */

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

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
  baseUrl: string = API_BASE,
): Promise<Artifact[]> {
  const response = await fetch(`${baseUrl}/api/projects/${projectId}/ingest_local_path`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ path }),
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
  slide_title: string | null;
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
  slide_title?: string | null;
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
  baseUrl: string = API_BASE,
): Promise<TrajectoryEvent[]> {
  const r = await fetch(`${baseUrl}/api/admin/runs/${runId}/trajectory`);
  if (!r.ok) throw new Error(`GET trajectory ${r.status}: ${await r.text()}`);
  return (await r.json()) as TrajectoryEvent[];
}
