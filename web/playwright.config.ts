import { defineConfig, devices } from "@playwright/test";

// The whole app with stand-ins for the outside services. Build the pages first: npm run build && npm run e2e
const port = 8124;
const onCI = Boolean(process.env.CI);

export default defineConfig({
  testDir: "tests",
  fullyParallel: true,
  forbidOnly: onCI,
  reporter: "list",
  use: {
    baseURL: `http://localhost:${port}`,
    trace: onCI ? "retain-on-failure" : "off",
    launchOptions: { executablePath: process.env.CHROMIUM || undefined },
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone in the dark", use: { ...devices["Pixel 7"], colorScheme: "dark" } },
  ],
  webServer: {
    command: `uv run python ../server/tests/for_browsers.py --port ${port}`,
    url: `http://localhost:${port}/api/health`,
    gracefulShutdown: { signal: "SIGTERM", timeout: 10_000 },
  },
});
