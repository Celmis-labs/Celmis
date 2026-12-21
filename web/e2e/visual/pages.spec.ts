/**
 * One full-page screenshot per page, theme and viewport, compared with the
 * baseline; plus, for the same visit, the console, the network and an
 * accessibility scan.
 *
 * The screenshot and the console/network checks can fail a page. The
 * accessibility scan cannot: it records what is there today, so a redesign
 * has a number to beat.
 */

import fs from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Response } from "@playwright/test";

import type { RunInfo } from "./auth.setup";
import {
  baselineDir,
  baseUrlOrUndefined,
  maxDiffPixelRatio,
  mode,
  reportDir,
  RUN_FILE,
  STORAGE_STATE,
} from "./env";
import {
  findings,
  guardRequests,
  settle,
  showsRateLimitError,
  waitForApiBudget,
  waitOutRateLimit,
  watchPage,
} from "./page-checks";
import {
  DESKTOP,
  GLOBAL_MASKS,
  MOBILE,
  ROUTES,
  screenshotName,
  THEMES,
  type Route,
  type Theme,
  type Viewport,
} from "./routes";

const SCREENSHOT_CSS = path.join(__dirname, "screenshot.css");
const MAX_RATE_LIMITED_ATTEMPTS = 3;

function readRun(): RunInfo {
  return JSON.parse(fs.readFileSync(RUN_FILE(), "utf8")) as RunInfo;
}

function writePageReport(name: string, report: unknown): void {
  const dir = path.join(reportDir(), "pages");
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, `${name}.json`), JSON.stringify(report, null, 2) + "\n");
}

function definePage(route: Route, theme: Theme, viewport: Viewport): void {
  const name = screenshotName(route, theme, viewport);
  const reportName = name.replace(/\.png$/, "");

  test(name, async ({ page, context }) => {
    const baseUrl = baseUrlOrUndefined();
    expect(baseUrl, "CELMIS_E2E_BASE_URL is not set").toBeTruthy();
    const origin = new URL(baseUrl!).origin;
    const run = readRun();

    let target = route.path;
    if (route.detail) {
      const resolved = run.resolved[route.slug];
      if (!resolved || "skipped" in resolved) {
        const reason = resolved && "skipped" in resolved ? resolved.skipped : "not resolved when the baseline was captured";
        writePageReport(reportName, { name, route: route.slug, theme, viewport: viewport.name, skipped: reason });
        console.log(`[visual] skipped ${name}: ${reason}`);
        test.skip(true, reason);
        return;
      }
      target = resolved.path;
    }

    await context.addCookies([{ name: "locale", value: "en", url: baseUrl! }]);
    await context.addInitScript((saved: string) => {
      window.localStorage.setItem("theme", saved);
      // The first-visit tour would otherwise open over the dashboard.
      window.localStorage.setItem("celmis:tour-done", "1");
    }, theme);
    // The clock stands still at the moment the baseline was captured, so
    // "3 days ago" reads the same next week. Timers keep running.
    await page.clock.setFixedTime(new Date(run.frozenTime));

    const blockedWrites = await guardRequests(context, origin);
    const checks = watchPage(page, origin, blockedWrites, route.slug);

    // A page the instance rate-limited is not a picture of the page. The
    // limit is per address, so somebody else's traffic can spend it: wait as
    // long as the server asked and open the page again, a few times at most.
    let response: Response | null = null;
    let unsettled: string[] = [];
    let rateLimitedAttempts = 0;
    const limited = async () =>
      checks.rateLimited || response?.status() === 429 || (await showsRateLimitError(page));
    for (;;) {
      await waitForApiBudget();
      checks.reset();
      response = await page.goto(target!);
      unsettled = await settle(page);
      if (!(await limited())) break;
      if (rateLimitedAttempts >= MAX_RATE_LIMITED_ATTEMPTS) break;
      rateLimitedAttempts += 1;
      const retryAfter = checks.retryAfter;
      // Leave the page first: some pages ask again in a loop when refused.
      await page.goto("about:blank");
      const waited = await waitOutRateLimit(retryAfter);
      console.log(
        `[visual] ${name}: the instance answered 429, waited ${Math.round(waited / 1000)} s ` +
          `and opened the page again (${rateLimitedAttempts}/${MAX_RATE_LIMITED_ATTEMPTS})`,
      );
    }
    const refuseRateLimited = async (when: string) => {
      if (!(await limited())) return;
      writePageReport(reportName, {
        name,
        route: route.slug,
        theme,
        viewport: viewport.name,
        rateLimitedAttempts,
        excluded: `rate-limited ${when}: no picture was kept`,
      });
      throw new Error(
        `${name}: the instance answered 429 (Too Many Requests) ${when}, after ${rateLimitedAttempts} retries. ` +
          "No picture of this page was kept. Something else is spending the instance's rate limit: " +
          "lower CELMIS_E2E_API_RPM, or run when the instance is quiet.",
      );
    };
    await refuseRateLimited("while the page loaded");
    const finalPath = new URL(page.url()).pathname;

    const masks = [...GLOBAL_MASKS, ...(route.masks ?? [])];
    const hidden = route.hidden ?? [];
    if (hidden.length > 0) {
      await page.addStyleTag({
        content: hidden.map((entry) => `${entry.selector} { display: none !important; }`).join("\n"),
      });
    }
    // As path segments: a plain string would have its dots turned into dashes.
    await expect.soft(page).toHaveScreenshot([name], {
      fullPage: true,
      animations: "disabled",
      caret: "hide",
      scale: "css",
      stylePath: SCREENSHOT_CSS,
      mask: masks.map((mask) => page.locator(mask.selector)),
      maxDiffPixelRatio: maxDiffPixelRatio(),
      timeout: 30_000,
    });

    // A 429 that arrived while the picture was being taken: the picture may
    // show the error. It must not stay in a baseline.
    if (await limited()) {
      if (mode() === "capture") fs.rmSync(path.join(baselineDir(), name), { force: true });
      await refuseRateLimited("while the picture was taken");
    }

    // The scan runs on the page as photographed, never before: axe scrolls
    // and touches the DOM. It records and does not judge.
    let axe: unknown;
    try {
      const results = await new AxeBuilder({ page }).analyze();
      axe = {
        violations: results.violations.map((violation) => ({
          id: violation.id,
          impact: violation.impact,
          help: violation.help,
          helpUrl: violation.helpUrl,
          tags: violation.tags,
          nodes: violation.nodes.length,
          targets: violation.nodes.slice(0, 5).map((node) => node.target.join(" ")),
        })),
        passes: results.passes.length,
        incomplete: results.incomplete.length,
      };
    } catch (error) {
      axe = { error: String(error) };
    }

    checks.stop();
    writePageReport(reportName, {
      name,
      route: route.slug,
      path: route.path ?? `${route.detail!.listPath} -> first object`,
      finalPath,
      redirected: route.path !== undefined && finalPath !== route.path,
      status: response?.status() ?? null,
      theme,
      viewport: viewport.name,
      unsettled,
      rateLimitedAttempts,
      apiRequests: checks.apiRequests,
      masks,
      hidden,
      consoleErrors: checks.consoleErrors,
      requestFailures: checks.requestFailures,
      blockedWrites,
      thirdPartyRequests: checks.thirdPartyRequests,
      axe,
    });

    expect.soft(response?.status() ?? 0, `${target} answered with an error status`).toBeLessThan(400);
    expect.soft(findings(checks.consoleErrors), "console errors").toEqual([]);
    expect.soft(findings(checks.requestFailures), "failed same-origin requests").toEqual([]);
  });
}

for (const viewport of [DESKTOP, MOBILE]) {
  for (const theme of THEMES) {
    for (const auth of ["session", "public"] as const) {
      const routes = ROUTES.filter(
        (route) => route.auth === auth && (!viewport.mobile || route.mobile === true),
      );
      if (routes.length === 0) continue;

      test.describe(`${viewport.name} ${theme} ${auth}`, () => {
        test.use({
          viewport: { width: viewport.width, height: viewport.height },
          isMobile: viewport.mobile,
          hasTouch: viewport.mobile,
          colorScheme: theme,
          storageState: auth === "session" ? STORAGE_STATE() : { cookies: [], origins: [] },
        });
        for (const route of routes) definePage(route, theme, viewport);
      });
    }
  }
}

