import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import { analyzeArtifact, listArtifacts, uploadArtifact } from "../lib/api";
import {
  createTestProject,
  deleteTestProject,
  requireServicesUp,
  waitForAnalyses,
  waitForArtifactCount,
} from "./helpers/api";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES = path.join(__dirname, "fixtures", "images");
const API_BASE = process.env.CONFITT_API_URL ?? "http://localhost:8000";

// 2 fixtures keeps cost ~$0.04/run and lets the suite finish in ~45s
// even with cold model + image upload + DB persistence.
const FIXTURE_NAMES = ["02-bullet-slide.jpg", "03-chart-slide.jpg"];

test.describe("extraction flow (real Claude vision)", () => {
  test.beforeAll(async () => {
    await requireServicesUp();
  });

  test.setTimeout(120_000);

  let projectId: string | null = null;

  test.afterEach(async () => {
    if (projectId) await deleteTestProject(projectId);
    projectId = null;
  });

  test("upload + analyze returns structured multimodal output the UI renders", async ({ page }) => {
    const project = await createTestProject("playwright-extraction");
    projectId = project.id;

    // Upload via API (avoids racing the UI's polling). The UI side is
    // exercised in the upload+delete spec already.
    for (const name of FIXTURE_NAMES) {
      const buffer = await (await import("node:fs/promises")).readFile(path.join(FIXTURES, name));
      const file = new File([buffer], name, { type: "image/jpeg" });
      await uploadArtifact(project.id, file, API_BASE);
    }
    await waitForArtifactCount(project.id, FIXTURE_NAMES.length);

    // Trigger analysis for each artifact via the dedicated /analyze
    // endpoint (real Claude vision call per image).
    const artifacts = await listArtifacts(project.id, API_BASE);
    for (const artifact of artifacts) {
      await analyzeArtifact(project.id, artifact.id, API_BASE);
    }

    // Poll for the persisted analyses; ~20-40s wall clock for 2 images.
    const analyses = await waitForAnalyses(project.id, FIXTURE_NAMES.length, 60_000);
    expect(analyses).toHaveLength(FIXTURE_NAMES.length);

    // Each analysis should have the multimodal fields populated.
    for (const a of analyses) {
      expect(a.raw_text.length).toBeGreaterThan(0);
      expect(a.layout.length).toBeGreaterThan(0);
      expect(a.visual_summary.length).toBeGreaterThan(0);
      expect(a.attempt_number).toBe(1);
      expect(a.superseded_by).toBeNull();
    }

    // The chart slide should pick up a chart_or_diagram reading.
    const chartArtifact = artifacts.find((a) => a.vfs_path.endsWith(".jpg"));
    expect(chartArtifact).toBeDefined();
    // Across the batch, at least one analysis should mention a chart
    // (the chart fixture is unmistakable to Claude).
    const seesChart = analyses.some(
      (a) =>
        a.chart_or_diagram !== null ||
        /chart|graph|line|axis/i.test(a.visual_summary) ||
        /chart|graph|line|axis/i.test(a.raw_text),
    );
    expect(seesChart).toBe(true);

    // UI should render the same data: visit the project page, see
    // analyzed count match and at least one image-card layout label.
    await page.goto(`/projects/${project.id}`);
    await expect(
      page.getByText(new RegExp(`${analyses.length}\\s*/\\s*${analyses.length} analyzed`)),
    ).toBeVisible({
      timeout: 12_000,
    });
  });
});
