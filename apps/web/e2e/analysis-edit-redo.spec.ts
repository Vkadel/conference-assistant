import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import {
  analyzeArtifact,
  editImageAnalysis,
  listImageAnalyses,
  redoImageAnalysis,
  uploadArtifact,
} from "../lib/api";
import {
  createTestProject,
  deleteTestProject,
  requireServicesUp,
  waitForArtifactCount,
} from "./helpers/api";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES = path.join(__dirname, "fixtures", "images");
const API_BASE = process.env.CONFITT_API_URL ?? "http://localhost:8000";

test.describe("analysis edit + redo", () => {
  test.beforeAll(async () => {
    await requireServicesUp();
  });

  test.setTimeout(120_000);

  let projectId: string | null = null;

  test.afterEach(async () => {
    if (projectId) await deleteTestProject(projectId);
    projectId = null;
  });

  test("edit creates a superseding row; redo with hint creates another with attempt+1", async () => {
    const project = await createTestProject("playwright-edit-redo");
    projectId = project.id;

    // Upload + analyze ONE image so we have a single baseline analysis.
    const buffer = await (
      await import("node:fs/promises")
    ).readFile(path.join(FIXTURES, "01-title-slide.jpg"));
    const file = new File([buffer], "01-title-slide.jpg", { type: "image/jpeg" });
    const uploaded = await uploadArtifact(project.id, file, API_BASE);
    const artifact = uploaded[0];
    if (!artifact) throw new Error("upload returned no artifacts");
    await waitForArtifactCount(project.id, 1);

    const initial = await analyzeArtifact(project.id, artifact.id, API_BASE);
    expect(initial.attempt_number).toBe(1);
    expect(initial.superseded_by).toBeNull();
    const originalSlideTitle = initial.slide_title;

    // -- EDIT --
    const edited = await editImageAnalysis(
      project.id,
      initial.id,
      {
        slide_title: "edited by playwright",
        user_notes: "this fixture is the synthetic title slide",
      },
      API_BASE,
    );
    expect(edited.id).not.toBe(initial.id); // new row
    expect(edited.attempt_number).toBe(initial.attempt_number + 1);
    expect(edited.superseded_by).toBeNull();
    expect(edited.slide_title).toBe("edited by playwright");
    expect(edited.user_notes).toBe("this fixture is the synthetic title slide");
    expect(edited.reviewed_at).not.toBeNull();

    // The original analysis row should now be superseded.
    const afterEdit = await listImageAnalyses(project.id, API_BASE);
    expect(afterEdit).toHaveLength(1); // listing returns only current
    expect(afterEdit[0]!.id).toBe(edited.id);
    expect(afterEdit[0]!.raw_text).toBe(initial.raw_text); // edit preserved unchanged fields

    // -- REDO with hint --
    const redone = await redoImageAnalysis(
      project.id,
      edited.id,
      "Pretend the slide title is exactly the phrase: REDONE TITLE",
      API_BASE,
    );
    expect(redone.id).not.toBe(edited.id);
    expect(redone.attempt_number).toBe(edited.attempt_number + 1);
    expect(redone.superseded_by).toBeNull();
    expect(redone.user_correction_hint).toContain("REDONE TITLE");

    // List should now reflect the redone row as current; edited and
    // initial are both superseded.
    const afterRedo = await listImageAnalyses(project.id, API_BASE);
    expect(afterRedo).toHaveLength(1);
    expect(afterRedo[0]!.id).toBe(redone.id);
    expect(afterRedo[0]!.attempt_number).toBe(3);

    // Real-Claude assertion is intentionally loose: we don't pin the
    // exact slide_title the hint produces (model behavior drifts), only
    // that the hint shaped the prompt and the run completed cleanly.
    void originalSlideTitle; // marker for the "was different before redo" intent
  });
});
