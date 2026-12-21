/**
 * Sign in once, and decide what this run looks at.
 *
 * The session goes into a storage-state file that every page test starts
 * from. The same step fixes the two things that must be identical between a
 * capture and the compares that follow it: the moment the pages believe it
 * is, and which object each detail page shows. Both are written next to the
 * baseline when capturing and read back from there when comparing.
 */

import fs from "node:fs";
import { expect, test as setup, type Page } from "@playwright/test";

import {
  authDir,
  baselineDir,
  BASELINE_META,
  mode,
  requireTarget,
  retake,
  MAX_SESSION_AGE_MS,
  RUN_FILE,
  SIGNED_IN_AT,
  STATE_OWNER,
  STORAGE_STATE,
  workspaceSlug,
} from "./env";
import { guardRequests, settle, SIGN_IN_WRITES } from "./page-checks";
import { ROUTES } from "./routes";

export type Resolved = Record<string, { path: string } | { skipped: string }>;
export type RunInfo = { frozenTime: string; workspace?: string; resolved: Resolved };

async function firstLink(page: Page, listPath: string, href: RegExp): Promise<string | null> {
  await page.goto(listPath);
  await settle(page);
  const hrefs = await page
    .locator("a[href]")
    .evaluateAll((links) => links.map((link) => link.getAttribute("href") ?? ""));
  return hrefs.find((value) => href.test(value)) ?? null;
}

setup("sign in and fix the run", async ({ browser }) => {
  setup.setTimeout(180_000);
  const target = requireTarget();
  fs.mkdirSync(authDir(), { recursive: true });

  const origin = new URL(target.baseUrl).origin;
  const owner = JSON.stringify({ baseUrl: target.baseUrl, email: target.email });

  // Every sign-in leaves a session record on the instance (it is listed under
  // Settings, MCP, Connected apps). So a saved session that still works is
  // used again, and the form is filled only when there is none.
  const reusable =
    fs.existsSync(STORAGE_STATE()) &&
    fs.existsSync(STATE_OWNER()) &&
    fs.readFileSync(STATE_OWNER(), "utf8") === owner &&
    fs.existsSync(SIGNED_IN_AT()) &&
    Date.now() - Number(fs.readFileSync(SIGNED_IN_AT(), "utf8")) < MAX_SESSION_AGE_MS;
  let context = await browser.newContext({
    baseURL: target.baseUrl,
    locale: "en-US",
    storageState: reusable ? STORAGE_STATE() : undefined,
  });
  await context.addInitScript(() => {
    // The first-visit tour would otherwise open over the dashboard.
    window.localStorage.setItem("celmis:tour-done", "1");
  });
  let blocked = await guardRequests(context, origin, SIGN_IN_WRITES);
  let page = await context.newPage();
  await page.goto("/dashboard");

  if (new URL(page.url()).pathname === "/login") {
    if (reusable) {
      // The saved session has ended. Start from nothing, not from its cookies.
      await context.close();
      context = await browser.newContext({ baseURL: target.baseUrl, locale: "en-US" });
      await context.addInitScript(() => {
        window.localStorage.setItem("celmis:tour-done", "1");
      });
      blocked = await guardRequests(context, origin, SIGN_IN_WRITES);
      page = await context.newPage();
    }
    await context.addCookies([{ name: "locale", value: "en", url: target.baseUrl }]);
    await page.goto("/login");
    await page.locator("#email").fill(target.email);
    await page.locator("#password").fill(target.password);
    await page.locator("#password").press("Enter");
    await expect(
      page,
      "Sign-in did not leave /login: check CELMIS_E2E_EMAIL and CELMIS_E2E_PASSWORD, " +
        "and that the instance offers password sign-in.",
    ).not.toHaveURL(/\/login/, { timeout: 30_000 });
    fs.writeFileSync(SIGNED_IN_AT(), String(Date.now()));
  }

  // Compare looks at the workspace the baseline was captured in.
  // A retake is a capture that stays inside the baseline it is adding to.
  const keepsBaseline = mode() === "compare" || retake();
  const baseline: RunInfo | null =
    keepsBaseline && fs.existsSync(BASELINE_META())
      ? (JSON.parse(fs.readFileSync(BASELINE_META(), "utf8")) as RunInfo)
      : null;
  if (keepsBaseline && !baseline) {
    throw new Error(
      `No baseline at ${baselineDir()} (baseline.json is missing). ` +
        "Run the capture mode first, or point CELMIS_E2E_BASELINE_DIR at an existing baseline.",
    );
  }
  const workspace = baseline ? baseline.workspace : workspaceSlug();
  // The cookie the workspace switcher sets. Without it the instance opens the
  // account's default workspace.
  await context.clearCookies({ name: "x-workspace" });
  if (workspace) {
    await context.addCookies([{ name: "x-workspace", value: workspace, url: target.baseUrl }]);
  }
  await context.addCookies([{ name: "locale", value: "en", url: target.baseUrl }]);
  await context.storageState({ path: STORAGE_STATE() });
  fs.writeFileSync(STATE_OWNER(), owner);

  let run: RunInfo;
  if (!baseline) {
    const resolved: Resolved = {};
    for (const route of ROUTES) {
      if (!route.detail) continue;
      const found = await firstLink(page, route.detail.listPath, route.detail.href);
      resolved[route.slug] = found
        ? { path: found }
        : { skipped: `no object to open: ${route.detail.listPath} lists no link matching ${route.detail.href}` };
    }
    run = { frozenTime: new Date().toISOString(), workspace, resolved };
    fs.mkdirSync(baselineDir(), { recursive: true });
    fs.writeFileSync(BASELINE_META(), JSON.stringify(run, null, 2) + "\n");
  } else {
    run = baseline;
  }
  fs.writeFileSync(RUN_FILE(), JSON.stringify(run, null, 2) + "\n");

  if (blocked.length > 0) {
    console.log(`[visual] writes refused during sign-in and route resolution: ${blocked.join(", ")}`);
  }
  await context.close();
});

