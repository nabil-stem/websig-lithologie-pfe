import { defineConfig, devices } from "@playwright/test";
import { fileURLToPath } from "node:url";

const cubeStatePath = fileURLToPath(new URL("./test-results/cube-state.json", import.meta.url));

export default defineConfig({
  testDir: "./tests/e2e",
  outputDir: "./test-results",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  reporter: [["list"], ["html", { outputFolder: "playwright-report", open: "never" }]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: process.env.E2E_BASE_URL || "http://localhost:8080",
    viewport: { width: 1680, height: 1100 },
    actionTimeout: 30_000,
    navigationTimeout: 30_000,
    serviceWorkers: "block",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "chromium", testMatch: /(?:activity|smoke|csv-errors|data|roi|shortcuts|m5)\.spec\.ts/ },
    { name: "cube", testMatch: /coregistration\.spec\.ts/ },
    {
      name: "annotation",
      testMatch: /annotation\.spec\.ts/,
      dependencies: ["cube"],
      use: { storageState: cubeStatePath },
    },
  ],
});
