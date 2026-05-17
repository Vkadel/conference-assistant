import { defineConfig, devices } from "@playwright/test";

/**
 * Playwright config for Confitt's full-stack smoke suite.
 *
 * Prerequisites (per apps/web/e2e/README.md): Postgres, FastAPI on :8000,
 * langgraph dev on :2024, and Next.js on :3000 must all be up before
 * `pnpm --filter web test:e2e`. The suite is real-Claude (per project
 * decision): expect ~$0.05-0.10 per run and ~60-90s wall clock.
 *
 * workers=1 to avoid Claude vision rate limits + sequential setup/
 * teardown of the shared Postgres rows. retries=0 because real-Claude
 * flake is signal, not noise — a re-run would mask whatever broke.
 */
export default defineConfig({
  testDir: ".",
  testMatch: "*.spec.ts",
  timeout: 120_000, // 2 min/test ceiling — extraction-flow legitimately needs this
  expect: { timeout: 5_000 },
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: 1,
  reporter: [["list"], ["html", { open: "never", outputFolder: "./playwright-report" }]],

  use: {
    baseURL: process.env.CONFITT_WEB_URL ?? "http://localhost:3000",
    actionTimeout: 10_000,
    navigationTimeout: 15_000,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },

  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
