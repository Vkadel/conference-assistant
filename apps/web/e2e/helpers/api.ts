/**
 * Test-side wrappers around the Confitt FastAPI backend.
 *
 * Re-uses the typed client in apps/web/lib/api.ts wherever possible so
 * the contract the tests assert is the same one the UI ships against.
 * Adds setup/teardown helpers (uniquely-named projects, polling waits)
 * the specs need.
 */
import { expect } from "@playwright/test";

import {
  createProject,
  deleteArtifact,
  getProject,
  listArtifacts,
  listImageAnalyses,
  type ImageAnalysis,
  type Project,
} from "../../lib/api";

const API_BASE = process.env.CONFITT_API_URL ?? "http://localhost:8000";

/** Default project shape — overridable per test. */
const PROJECT_DEFAULTS = {
  year: 2026,
  dates_start: "2026-05-13",
  dates_end: "2026-05-14",
  audience_profile: "engineers running LLM features in production",
};

/** Create a project with a timestamped name so concurrent runs don't clash. */
export async function createTestProject(
  prefix: string,
  overrides?: Partial<Project>,
): Promise<Project> {
  const name = `${prefix}-${Date.now()}`;
  return createProject(
    {
      ...PROJECT_DEFAULTS,
      ...overrides,
      name,
    },
    API_BASE,
  );
}

/** Tear down everything attached to a test project. */
export async function deleteTestProject(projectId: string): Promise<void> {
  // FK cascades handle artifacts -> image_analyses, but the VFS files
  // and the project row itself need explicit removal.
  const artifacts = await listArtifacts(projectId, API_BASE).catch(() => []);
  for (const a of artifacts) {
    await deleteArtifact(projectId, a.id, API_BASE).catch(() => {
      /* best-effort */
    });
  }
  const r = await fetch(`${API_BASE}/api/projects/${projectId}`, { method: "DELETE" });
  // Project DELETE endpoint may not exist yet — tolerate 404/405. Test
  // isolation comes from unique project names, not deletion.
  if (!r.ok && r.status !== 404 && r.status !== 405) {
    // Don't throw — teardown failures shouldn't mask test results.
    console.warn(`teardown: DELETE /projects/${projectId} returned ${r.status}`);
  }
}

/** Poll listImageAnalyses until we get at least `minCount` non-superseded rows. */
export async function waitForAnalyses(
  projectId: string,
  minCount: number,
  timeoutMs = 90_000,
): Promise<ImageAnalysis[]> {
  const start = Date.now();
  let last: ImageAnalysis[] = [];
  while (Date.now() - start < timeoutMs) {
    last = await listImageAnalyses(projectId, API_BASE);
    if (last.length >= minCount) return last;
    await sleep(2000);
  }
  throw new Error(
    `waitForAnalyses: got ${last.length}/${minCount} after ${timeoutMs}ms for project ${projectId}`,
  );
}

/** Poll listArtifacts until the count matches expectation. */
export async function waitForArtifactCount(
  projectId: string,
  expected: number,
  timeoutMs = 15_000,
): Promise<void> {
  const start = Date.now();
  let lastCount = -1;
  while (Date.now() - start < timeoutMs) {
    const arts = await listArtifacts(projectId, API_BASE);
    lastCount = arts.length;
    if (lastCount === expected) return;
    await sleep(500);
  }
  throw new Error(
    `waitForArtifactCount: got ${lastCount}, expected ${expected} after ${timeoutMs}ms`,
  );
}

/** Verify the API is up before we start — fail fast with a clear message. */
export async function requireServicesUp(): Promise<void> {
  const checks = [
    { name: "FastAPI", url: `${API_BASE}/healthz` },
    { name: "Next.js", url: process.env.CONFITT_WEB_URL ?? "http://localhost:3000" },
  ];
  for (const check of checks) {
    const r = await fetch(check.url).catch(() => null);
    expect(
      r?.ok,
      `${check.name} unreachable at ${check.url} — start dev services per e2e/README.md`,
    ).toBe(true);
  }
}

/** Verify langgraph dev is reachable — only the agent spec needs this. */
export async function requireLanggraphUp(): Promise<void> {
  const url = process.env.CONFITT_LANGGRAPH_URL ?? "http://localhost:2024";
  const r = await fetch(`${url}/ok`).catch(() => null);
  expect(
    r?.ok,
    `langgraph dev unreachable at ${url}/ok — start with: cd apps/agent && uv run langgraph dev --port 2024 --no-browser --allow-blocking`,
  ).toBe(true);
}

/** Re-export getProject so specs don't reach into lib/api.ts directly. */
export { getProject };

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
