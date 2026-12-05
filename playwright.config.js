// Browser tests: the Command Center touchscreen (demo mode, frozen clock, recorded feeds) and the public site.
// Run: npm run e2e   (Node version in .nvmrc). Python must already be set up: uv sync.
const { defineConfig } = require("@playwright/test");

const CENTER = 8095, SITE = 8096, PLAY = 8097;
const DEMO_ENV = { SKYWAVE_DEMO: "1", SKYWAVE_NOW: require("fs").readFileSync("apps/demo-data/now.txt", "utf8").trim(),
                   SKYWAVE_DATA: require("path").resolve(".data"), SKYWAVE_USB: require("path").resolve("test-results/no-usb-stick") };

module.exports = defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : "list",
  use: { trace: "retain-on-failure", screenshot: "only-on-failure" },
  projects: [
    { name: "center", testMatch: /center\..*spec\.js/, use: { baseURL: `http://localhost:${CENTER}`, viewport: { width: 1280, height: 720 } } },
    { name: "site", testMatch: /site\..*spec\.js/, use: { baseURL: `http://localhost:${SITE}` } },
    // levels, logbook, setup: these change the demo server's state, so they get a server of their own
    { name: "play", testMatch: /play\..*spec\.js/, use: { baseURL: `http://localhost:${PLAY}`, viewport: { width: 1280, height: 720 } } },
  ],
  webServer: [
    {
      command: `uv run --locked python -m skywave_center.server`,
      cwd: "apps/center",
      env: { ...DEMO_ENV, SKYWAVE_PORT: String(CENTER) },
      url: `http://localhost:${CENTER}/api/status`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      command: `uv run --locked python -m skywave_center.server`,
      cwd: "apps/center",
      env: { ...DEMO_ENV, SKYWAVE_PORT: String(PLAY) },
      url: `http://localhost:${PLAY}/api/status`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      command: `uv run --locked python tools/build_site.py && uv run --locked python -m http.server ${SITE} --bind 127.0.0.1 --directory site/dist`,
      url: `http://localhost:${SITE}/`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
  ],
});
