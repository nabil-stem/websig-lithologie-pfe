import { defineConfig, devices } from "@playwright/test";

// Narrated demo video (not a test suite): `npx playwright test -c playwright.demo.config.ts`.
// Needs the Docker stack with the Khouribga scenes prepared. Output: test-results-demo/**/video.webm
export default defineConfig({
  testDir: "./tests/demo",
  outputDir: "./test-results-demo",
  workers: 1,
  retries: 0,
  timeout: 15 * 60_000,
  expect: { timeout: 30_000 },
  reporter: [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: process.env.E2E_BASE_URL || "http://localhost:8080",
    viewport: { width: 1600, height: 900 },
    video: { mode: "on", size: { width: 1600, height: 900 } },
    launchOptions: { slowMo: 120 },
    actionTimeout: 30_000,
    navigationTimeout: 30_000,
    serviceWorkers: "block",
  },
});
