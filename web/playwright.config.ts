/**
 * Browser screenshot tests against a RUNNING Celmis instance.
 *
 * There is no `webServer` here on purpose: the pages are only worth
 * photographing with a backend and data behind them, and this config does not
 * know how to start one. See e2e/README.md.
 */

import { defineConfig } from "@playwright/test";

import { baselineDir, baseUrlOrUndefined, mode, outputDir } from "./e2e/visual/env";

const capturing = mode() === "capture";

export default defineConfig({
  testDir: "./e2e/visual",
  outputDir: outputDir(),
  globalSetup: "./e2e/visual/clean.ts",
  globalTeardown: "./e2e/visual/report.ts",

  // `{arg}` is the name each test gives its picture:
  // <route-slug>.<theme>.<viewport>.png, flat, in the baseline folder.
  snapshotPathTemplate: `${baselineDir()}/{arg}{ext}`,
  // capture rewrites every picture; compare never writes one, so a page with
  // no baseline fails instead of quietly creating its own.
  updateSnapshots: capturing ? "all" : "none",

  // One page at a time by default. The API's rate limit is per address and
  // per minute, so more workers do not make the run faster: they share the
  // same budget (see page-checks.ts), and split it between them.
  fullyParallel: true,
  workers: Number(process.env.CELMIS_E2E_WORKERS ?? 1),
  // No retries: a page that differs on the first look and matches on the
  // second is a flaky page, and the point is to find those.
  retries: 0,
  // Long, because a rate-limited page waits for the next minute, up to three times.
  timeout: 420_000,
  reporter: [["list"]],

  use: {
    baseURL: baseUrlOrUndefined(),
    browserName: "chromium",
    locale: "en-US",
    timezoneId: "UTC",
    deviceScaleFactor: 1,
    reducedMotion: "reduce",
    // The app registers a service worker for push; it has no place here.
    serviceWorkers: "block",
    trace: "off",
    video: "off",
  },

  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts$/ },
    { name: "pages", testMatch: /pages\.spec\.ts$/, dependencies: ["setup"] },
  ],
});
