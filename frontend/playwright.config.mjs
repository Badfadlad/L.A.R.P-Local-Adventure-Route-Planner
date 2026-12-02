// End-to-end + UI tests with Playwright (Part 5 + extra credit).
// Runs the real site against the real backend in real browsers:
// Chrome, Firefox and Safari (WebKit) on desktop, plus phone-sized Chrome and Safari.
//
//   npx playwright install          # first time only: downloads the browsers
//   npm run test:e2e                # starts its own backend + frontend and runs everything
//
// The tests are isolated from your dev setup: they use ports 8100 (backend) and
// 3100 (frontend), a throwaway backend/e2e.db that is deleted on every run, and a
// random SECRET_KEY. They never touch the dev database (larp.db) or ports 8000/3000.
import { randomBytes } from "node:crypto";
import { defineConfig, devices } from "@playwright/test";

const E2E_BACKEND_PORT = 8100;
const E2E_FRONTEND_PORT = 3100;

const baseURL = process.env.E2E_BASE_URL || `http://localhost:${E2E_FRONTEND_PORT}`;
const apiURL = process.env.E2E_API_URL || `http://localhost:${E2E_BACKEND_PORT}/api/v1`;
process.env.E2E_API_URL = apiURL; // e2e/helpers.js reads this

// Never run the tests against the dev servers.
for (const [name, value] of [["E2E_BASE_URL", baseURL], ["E2E_API_URL", apiURL]]) {
  const port = new URL(value).port;
  if (port === "3000" || port === "8000") {
    throw new Error(`${name} points at a dev server port (${value}). The e2e tests use ports 3100 and 8100.`);
  }
}

const chromePath = process.env.PW_CHROMIUM_PATH; // optional: use an already-installed Chrome
const chromeLaunch = chromePath ? { launchOptions: { executablePath: chromePath } } : {};

// A fresh signing key for every run; it only lives in this process and the servers it starts.
const e2eSecretKey = randomBytes(48).toString("base64url");

// Run the backend with the project's own virtualenv (the command runs in ../backend).
const python = process.platform === "win32" ? '".venv\\Scripts\\python.exe"' : ".venv/bin/python";
const backendCommand = [
  `${python} scripts/e2e_reset_db.py`,
  `${python} -m alembic upgrade head`,
  `${python} scripts/seed.py`,
  `${python} -m uvicorn app.main:app --app-dir src --port ${E2E_BACKEND_PORT}`,
].join(" && ");

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false, // tests share one backend database
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "desktop-chrome", use: { ...devices["Desktop Chrome"], ...chromeLaunch } },
    { name: "desktop-firefox", use: { ...devices["Desktop Firefox"] } },
    { name: "desktop-safari", use: { ...devices["Desktop Safari"] } },
    { name: "mobile-chrome", use: { ...devices["Pixel 7"], ...chromeLaunch } },
    { name: "mobile-safari", use: { ...devices["iPhone 14"] } },
  ],
  webServer: [
    {
      // FastAPI backend on its own throwaway database (backend/e2e.db).
      command: backendCommand,
      cwd: "../backend",
      env: {
        ...process.env,
        // Never make paid calls from e2e, even when the repo-root .env has real keys
        // (real environment variables beat .env files).
        GOOGLE_MAPS_SERVER_KEY: "",
        GOOGLE_MAPS_BROWSER_KEY: "",
        ANTHROPIC_API_KEY: "",
        EXTERNAL_APIS_ENABLED: "false",
        DATABASE_URL: "sqlite:///./e2e.db",
        SECRET_KEY: e2eSecretKey,
        CORS_ORIGINS: `http://localhost:${E2E_FRONTEND_PORT}`,
      },
      url: `http://localhost:${E2E_BACKEND_PORT}/docs`,
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      // Production build in its own folder (.next-e2e) so a normal `.next` is left alone.
      command: `npm run build && npx next start -p ${E2E_FRONTEND_PORT}`,
      env: {
        ...process.env,
        NEXT_PUBLIC_API_URL: `http://localhost:${E2E_BACKEND_PORT}/api/v1`,
        NEXT_DIST_DIR: ".next-e2e",
        PORT: String(E2E_FRONTEND_PORT),
      },
      url: `http://localhost:${E2E_FRONTEND_PORT}`,
      reuseExistingServer: false,
      timeout: 300_000,
    },
  ],
});
