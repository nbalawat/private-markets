import { defineConfig, devices } from "@playwright/test";

/** E2E against the FastAPI app serving the built SPA (npm run build first):
 *   cd .. && PM_APP_MODE=local uvicorn server.main:app --port 8000
 *   npx playwright test            (PM_BASE_URL overrides the target) */
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.PM_BASE_URL ?? "http://localhost:8000",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
});
