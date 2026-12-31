import { randomBytes } from "node:crypto";
import { defineConfig, devices } from "@playwright/test";

// Other ports than in development, so that both can run at the same time.
const api = "http://127.0.0.1:8010";
const web = "http://localhost:3010";
const ci = !!process.env.CI;
// Chrome is on most machines already; CI installs the browser that Playwright ships.
const channel = process.env.E2E_CHANNEL ?? (ci ? undefined : "chrome");

/** Tests the built dashboard against a real API, worker and database. Run the build first. */
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  workers: 3,
  retries: ci ? 1 : 0,
  forbidOnly: ci,
  reporter: ci ? [["list"], ["html", { open: "never" }]] : "list",
  use: { baseURL: web, trace: "retain-on-failure", channel },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], channel }, testIgnore: /mobile/ },
    { name: "mobile", use: { ...devices["Pixel 7"], channel }, testMatch: /mobile/ },
  ],
  webServer: [
    {
      command: "uv run python scripts/dev_stack.py --port 8010 --data .pgdata-e2e",
      cwd: "../..",
      url: `${api}/health/ready`,
      timeout: 90_000,
      env: {
        ...(process.env.E2E_DATABASE_URL && {
          TRACEPROOF_DATABASE_URL: process.env.E2E_DATABASE_URL,
        }),
        TRACEPROOF_JWT_SECRET: randomBytes(32).toString("hex"),
        TRACEPROOF_AUTH_RATE_LIMIT_PER_MINUTE: "300",
        TRACEPROOF_LOG_LEVEL: "WARNING",
      },
    },
    {
      command: "npx next start -p 3010",
      url: `${web}/login`,
      env: { TRACEPROOF_API_URL: api, TRACEPROOF_INSECURE_COOKIES: "true" },
    },
  ],
});
