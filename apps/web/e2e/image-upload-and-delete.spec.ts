import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

import { listArtifacts } from "../lib/api";
import {
  createTestProject,
  deleteTestProject,
  requireServicesUp,
  waitForArtifactCount,
} from "./helpers/api";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES = path.join(__dirname, "fixtures", "images");
const API_BASE = process.env.CONFITT_API_URL ?? "http://localhost:8000";

const FIXTURE_NAMES = ["01-title-slide.jpg", "02-bullet-slide.jpg", "03-chart-slide.jpg"];

test.describe("image upload and delete", () => {
  test.beforeAll(async () => {
    await requireServicesUp();
  });

  let projectId: string | null = null;

  test.afterEach(async () => {
    if (projectId) await deleteTestProject(projectId);
    projectId = null;
  });

  test("uploaded images appear as thumbnails; delete removes them from UI + DB", async ({
    page,
  }) => {
    const project = await createTestProject("playwright-upload");
    projectId = project.id;

    await page.goto(`/projects/${project.id}`);
    await expect(page.getByRole("heading", { name: project.name })).toBeVisible();

    // Drop all three fixtures into the uploader's hidden <input type="file">.
    const fileInput = page.locator('input[type="file"]').first();
    await fileInput.setInputFiles(FIXTURE_NAMES.map((n) => path.join(FIXTURES, n)));

    // API should now have all three artifacts (one per file).
    await waitForArtifactCount(project.id, FIXTURE_NAMES.length);

    // Carousel polls every 3s; allow the UI a tick to catch up.
    await expect(async () => {
      const artifactsApi = await listArtifacts(project.id, API_BASE);
      expect(artifactsApi).toHaveLength(FIXTURE_NAMES.length);
      // Each artifact should produce an <img> in the carousel.
      const imageCount = await page
        .locator("img[alt]")
        .filter({ hasNot: page.locator('img[alt=""]') })
        .count();
      expect(imageCount).toBeGreaterThanOrEqual(FIXTURE_NAMES.length);
    }).toPass({ timeout: 12_000 });

    // Counter should read "0 / 3 analyzed" (no extraction has run).
    await expect(page.getByText(/0\s*\/\s*3 analyzed/)).toBeVisible({ timeout: 8_000 });

    // Delete the first card. The browser-native confirm() must be accepted.
    page.once("dialog", (dialog) => dialog.accept());
    await page
      .getByRole("button", { name: /🗑\s*delete/ })
      .first()
      .click();

    // Wait for the count to drop server-side; UI catches up on the next poll.
    await waitForArtifactCount(project.id, FIXTURE_NAMES.length - 1);
    await expect(page.getByText(/0\s*\/\s*2 analyzed/)).toBeVisible({ timeout: 8_000 });
  });
});
