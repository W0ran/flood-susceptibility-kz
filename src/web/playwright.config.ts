import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  maxFailures: 3,
  timeout: 30000,
  expect: { timeout: 10000 },
  reporter: [
    ["list"],
    ["json", { outputFile: "test-results/browser-results.json" }],
  ],
  use: {
    baseURL: "http://127.0.0.1:5179",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1440, height: 900 },
      },
    },
    {
      name: "firefox",
      testMatch: /(basic|search|explanation)\.spec\.ts/,
      use: {
        ...devices["Desktop Firefox"],
        viewport: { width: 1440, height: 900 },
      },
    },
    {
      name: "webkit",
      testMatch: /(basic|search|explanation)\.spec\.ts/,
      use: {
        ...devices["Desktop Safari"],
        viewport: { width: 1440, height: 900 },
      },
    },
  ],
  webServer: [
    {
      command: "npm run build && npm run preview -- --port 5178",
      url: "http://127.0.0.1:5178",
      timeout: 120000,
      reuseExistingServer: false,
      env: {
        VITE_ENABLE_SYNTHETIC_TESTS: "false",
        VITE_BASEMAP_ENABLED: "false",
      },
    },
    {
      command:
        "npm run build:test && npm run preview -- --port 5179 --outDir dist-synthetic --bypass-lock",
      url: "http://127.0.0.1:5179",
      timeout: 120000,
      reuseExistingServer: false,
      env: {
        VITE_ENABLE_SYNTHETIC_TESTS: "true",
        VITE_BASEMAP_ENABLED: "false",
      },
    },
  ],
});
