import { expect, test } from "@playwright/test";

import { deleteTestProject, getProject, requireServicesUp } from "./helpers/api";

const API_BASE = process.env.CONFITT_API_URL ?? "http://localhost:8000";

test.describe("project creation", () => {
  test.beforeAll(async () => {
    await requireServicesUp();
  });

  let createdProjectId: string | null = null;

  test.afterEach(async () => {
    if (createdProjectId) {
      await deleteTestProject(createdProjectId);
      createdProjectId = null;
    }
  });

  test("creates a project via the form and renders it on the project page", async ({ page }) => {
    await page.goto("/projects/new");
    const name = `playwright-project-creation-${Date.now()}`;

    await page.getByLabel("Name").fill(name);
    await page.getByLabel("Year").fill("2026");
    await page.getByLabel("Start date").fill("2026-05-13");
    await page.getByLabel("End date").fill("2026-05-14");
    await page.getByLabel("Audience profile").fill("engineers shipping LLM features");

    await page.getByRole("button", { name: /create/i }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}/, { timeout: 10_000 });

    // Pull the new project id out of the URL for teardown.
    const match = page.url().match(/\/projects\/([0-9a-f-]{36})/);
    expect(match).not.toBeNull();
    const newProjectId = match![1]!;
    createdProjectId = newProjectId;

    // Project should be readable through the API now.
    const project = await getProject(newProjectId, API_BASE);
    expect(project.name).toBe(name);
    expect(project.audience_profile).toContain("engineers");

    // Project page should render the heading + audience profile + the
    // three-phase stepper landed in the rewrite.
    await expect(page.getByRole("heading", { name })).toBeVisible();
    await expect(page.getByText("engineers shipping LLM features", { exact: false })).toBeVisible();
    // Stepper at the top of the project page — three labelled steps.
    await expect(page.getByText("Extraction", { exact: true })).toBeVisible();
    await expect(page.getByText("Search", { exact: true })).toBeVisible();
    await expect(page.getByText("Synthesis", { exact: true })).toBeVisible();
  });
});
