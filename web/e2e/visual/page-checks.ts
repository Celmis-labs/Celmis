/**
 * What a page is allowed to do while it is being photographed, and what it
 * is caught doing.
 *
 * Four things happen here:
 *   - writes are refused before they leave the browser, so a run against a
 *     shared instance cannot change it, whatever a page does on load;
 *   - API calls are counted and paced, so the run stays under the rate limit;
 *   - console errors and failed same-origin requests are collected per page;
 *   - each of them is either a finding or allowed, by a list with reasons.
 */

import type { BrowserContext, ConsoleMessage, Page, Request, Response } from "@playwright/test";

export type Allowed = { pattern: RegExp; reason: string };

/** Requests that change nothing on the server although they are not GETs.
 *  Matched against `METHOD path`. Everything else that is not a read is
 *  refused and recorded under `blockedWrites`. */
export const ALLOWED_WRITES: Allowed[] = [];

/** The one write the sign-in step makes. Not allowed anywhere else. */
export const SIGN_IN_WRITES: Allowed[] = [
  {
    pattern: /^POST \/api\/auth\/callback\/credentials$/,
    reason: "the sign-in itself: creates a session, changes no data",
  },
];

/** Console errors that are not findings. Matched against the message text,
 *  which ends with the path of the resource when the browser names one. */
export const ALLOWED_CONSOLE: Allowed[] = [];

/** Same-origin request failures that are not findings. Matched against
 *  `METHOD path -> status-or-error`. */
export const ALLOWED_REQUEST_FAILURES: Allowed[] = [
  {
    pattern: / -> net::ERR_ABORTED$/,
    reason:
      "a request the page cancelled itself: a superseded query, a prefetch dropped on navigation, " +
      "a stream closed when the page is left",
  },
];

/**
 * Real defects of the product that the baseline was captured with. They are
 * findings, and the reports count them as such (`known`), but they do not
 * fail a page: the harness exists to notice what CHANGES, and a page that
 * was already throwing would otherwise be red before anybody touched it.
 * Fix the defect, then delete its entry; the entry never widens.
 *
 * `route` is the slug in routes.ts; `text` is matched against a console
 * message or a `METHOD path -> status` line.
 */
export const KNOWN_FINDINGS: { route: string; text: RegExp; reason: string }[] = [
  {
    route: "review-settings",
    text: /^uncaught: Minified React error #418/,
    reason:
      "3.2.9: /review-settings fails hydration (React #418, server and client markup differ) in a plain " +
      "browser too, with no frozen clock and the local time zone; React re-renders on the client and the page works",
  },
  {
    route: "admin-logs",
    text: /^GET \/backend\/api\/ops\/(logs|diag) -> 403$|status of 403 \(Forbidden\) \(\/backend\/api\/ops\/(logs|diag)\)$/,
    reason:
      "3.2.9: for an account that is not a global administrator /admin/logs shows its gate and still asks " +
      "for the log and the diagnostics, which the API refuses",
  },
];

const READS = new Set(["GET", "HEAD", "OPTIONS"]);

function allowedBy(list: Allowed[], text: string): Allowed | undefined {
  return list.find((entry) => entry.pattern.test(text));
}

function pathOf(url: string): string {
  try {
    const parsed = new URL(url);
    return parsed.pathname;
  } catch {
    return url;
  }
}

/**
 * The API allows one address a fixed number of requests per clock minute
 * (240 by default, `CELMIS_RL_DEFAULT` in src/api/middleware.py), and behind
 * a reverse proxy every browser on the machine is the same address. A run
 * that spends the whole allowance gets 429s on its own pages and hands them
 * to whoever else is using the instance. So the harness counts what it sends
 * and keeps to a budget: half the default limit unless told otherwise.
 *
 * The budget holds over ANY sixty seconds, not per clock minute: the server's
 * window is a clock minute, and a budget counted the same way could spend
 * itself twice across a boundary.
 */
const API_PREFIX = "/backend/";
const WINDOW_MS = 60_000;
/** Requests one page is assumed to need. A page is not started while fewer
 *  than this are left. */
const PAGE_RESERVE = 40;

function apiBudget(): number {
  const raw = process.env.CELMIS_E2E_API_RPM?.trim();
  const total = raw ? Number(raw) : 120;
  if (!Number.isFinite(total) || total < PAGE_RESERVE) {
    throw new Error(`CELMIS_E2E_API_RPM must be a number of at least ${PAGE_RESERVE}, got "${raw}".`);
  }
  // Each worker is its own process with its own count.
  const workers = Number(process.env.CELMIS_E2E_WORKERS ?? 1) || 1;
  return Math.max(PAGE_RESERVE, Math.floor(total / workers));
}

/** When each API request of the last minute was sent. */
const sent: number[] = [];

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Wait until at least `needed` requests of the budget are free. */
async function waitForFree(needed: number): Promise<void> {
  const budget = apiBudget();
  for (;;) {
    const now = Date.now();
    while (sent.length > 0 && now - sent[0] >= WINDOW_MS) sent.shift();
    if (budget - sent.length >= needed) return;
    // The request that has to age out before `needed` are free.
    const blocker = sent[sent.length - (budget - needed) - 1] ?? sent[0];
    await sleep(Math.max(50, blocker + WINDOW_MS - now + 50));
  }
}

/** Call before opening a page: waits while too little of the budget is left
 *  for a whole page. */
export async function waitForApiBudget(): Promise<void> {
  await waitForFree(PAGE_RESERVE);
}

/** Wait out a 429: for as long as the server said in `Retry-After`, or, when
 *  it did not say, until its next window, which is the clock minute. */
export async function waitOutRateLimit(retryAfterSeconds: number | null): Promise<number> {
  const untilNextWindow = WINDOW_MS - (Date.now() % WINDOW_MS);
  const asked = retryAfterSeconds !== null ? retryAfterSeconds * 1_000 : untilNextWindow;
  // Never longer than two windows, whatever the header says.
  const wait = Math.min(Math.max(asked, 1_000), 2 * WINDOW_MS) + 1_000;
  await sleep(wait);
  return wait;
}

/** The words the API answers a 429 with, as a page shows them when it prints
 *  the error instead of its content. */
const RATE_LIMIT_TEXT = /rate limit exceeded|too many requests/i;

/** Whether the page is showing a rate-limit error. The network check sees a
 *  429 this visit made; this one sees a page that is showing one anyway. */
export async function showsRateLimitError(page: Page): Promise<boolean> {
  const text = await page.evaluate(() => document.body?.innerText ?? "").catch(() => "");
  return RATE_LIMIT_TEXT.test(text);
}

async function countApiRequest(): Promise<void> {
  // A page that needs more than its reserve is held back, not refused.
  await waitForFree(1);
  sent.push(Date.now());
}

/** Stand between the pages and the instance: refuse every same-origin
 *  request that is not a read, except `allowed`, and pace the API calls.
 *  Returns the list the refusals are appended to. */
export async function guardRequests(
  context: BrowserContext,
  origin: string,
  allowed: Allowed[] = ALLOWED_WRITES,
): Promise<string[]> {
  const blocked: string[] = [];
  await context.route(
    (url) => url.origin === origin,
    async (route) => {
      const request = route.request();
      const method = request.method();
      const requestPath = pathOf(request.url());
      if (!READS.has(method)) {
        const line = `${method} ${requestPath}`;
        if (!allowedBy(allowed, line)) {
          blocked.push(line);
          return route.abort("blockedbyclient");
        }
      }
      if (requestPath.startsWith(API_PREFIX)) await countApiRequest();
      return route.fallback();
    },
  );
  return blocked;
}

export type Finding = { text: string; allowedBecause?: string; known?: string };

export type PageChecks = {
  consoleErrors: Finding[];
  requestFailures: Finding[];
  thirdPartyRequests: string[];
  /** How many times each API path was requested. A page that asks for the
   *  same thing forty times is worth seeing. */
  apiRequests: Record<string, number>;
  /** The instance answered 429 to something on this page. */
  rateLimited: boolean;
  /** The longest `Retry-After` among those answers, in seconds. */
  retryAfter: number | null;
  /** Forget what was collected, before the page is opened again. */
  reset(): void;
  stop(): void;
};

/** Start collecting on `page`. Call before the navigation. */
export function watchPage(
  page: Page,
  origin: string,
  blockedWrites: string[],
  routeSlug: string,
): PageChecks {
  const knownAs = (text: string) =>
    KNOWN_FINDINGS.find((entry) => entry.route === routeSlug && entry.text.test(text))?.reason;
  const consoleErrors: Finding[] = [];
  const requestFailures: Finding[] = [];
  const thirdParty = new Set<string>();
  const apiRequests = new Map<string, number>();
  let rateLimited = false;
  let retryAfter: number | null = null;

  const sameOrigin = (url: string) => {
    try {
      return new URL(url).origin === origin;
    } catch {
      return false;
    }
  };

  const addConsole = (text: string) => {
    // A refused write is reported by the browser as a failed resource. It is
    // the harness's doing, recorded under blockedWrites, and not the page's.
    const fromRefusal = /ERR_BLOCKED_BY_CLIENT/.test(text);
    const allowed = allowedBy(ALLOWED_CONSOLE, text);
    consoleErrors.push({
      text,
      allowedBecause: fromRefusal
        ? "the harness refused a write (see blockedWrites)"
        : allowed?.reason,
      known: knownAs(text),
    });
  };

  const addFailure = (request: Request, outcome: string) => {
    const line = `${request.method()} ${pathOf(request.url())} -> ${outcome}`;
    const refused =
      outcome === "net::ERR_BLOCKED_BY_CLIENT" &&
      blockedWrites.includes(`${request.method()} ${pathOf(request.url())}`);
    const allowed = allowedBy(ALLOWED_REQUEST_FAILURES, line);
    requestFailures.push({
      text: line,
      allowedBecause: refused ? "the harness refused a write (see blockedWrites)" : allowed?.reason,
      known: knownAs(line),
    });
  };

  const onConsole = (message: ConsoleMessage) => {
    if (message.type() !== "error") return;
    // "Failed to load resource" does not say which one; the location does.
    const source = message.location().url;
    const where = source && sameOrigin(source) ? ` (${pathOf(source)})` : "";
    addConsole(`${message.text()}${where}`);
  };
  const onPageError = (error: Error) => addConsole(`uncaught: ${error.message}`);
  const onRequest = (request: Request) => {
    const url = request.url();
    if (url.startsWith("data:") || url.startsWith("blob:") || url.startsWith("about:")) return;
    if (!sameOrigin(url)) {
      try {
        thirdParty.add(new URL(url).origin);
      } catch {
        thirdParty.add(url);
      }
      return;
    }
    const requestPath = pathOf(url);
    if (requestPath.startsWith(API_PREFIX)) {
      const key = `${request.method()} ${requestPath}`;
      apiRequests.set(key, (apiRequests.get(key) ?? 0) + 1);
    }
  };
  const onRequestFailed = (request: Request) => {
    if (!sameOrigin(request.url())) return;
    addFailure(request, request.failure()?.errorText ?? "failed");
  };
  const onResponse = (response: Response) => {
    if (!sameOrigin(response.url())) return;
    if (response.status() === 429) {
      rateLimited = true;
      const header = Number(response.headers()["retry-after"]);
      if (Number.isFinite(header) && header >= 0) retryAfter = Math.max(retryAfter ?? 0, header);
    }
    if (response.status() >= 400) addFailure(response.request(), String(response.status()));
  };

  page.on("console", onConsole);
  page.on("pageerror", onPageError);
  page.on("request", onRequest);
  page.on("requestfailed", onRequestFailed);
  page.on("response", onResponse);

  return {
    consoleErrors,
    requestFailures,
    get thirdPartyRequests() {
      return [...thirdParty].sort();
    },
    get apiRequests() {
      return Object.fromEntries([...apiRequests].sort((a, b) => b[1] - a[1]));
    },
    get rateLimited() {
      return rateLimited;
    },
    get retryAfter() {
      return retryAfter;
    },
    reset() {
      consoleErrors.length = 0;
      requestFailures.length = 0;
      thirdParty.clear();
      apiRequests.clear();
      rateLimited = false;
      retryAfter = null;
    },
    stop() {
      page.off("console", onConsole);
      page.off("pageerror", onPageError);
      page.off("request", onRequest);
      page.off("requestfailed", onRequestFailed);
      page.off("response", onResponse);
    },
  };
}

export function findings(list: Finding[]): string[] {
  return list.filter((entry) => !entry.allowedBecause && !entry.known).map((entry) => entry.text);
}

/** Wait until the page has stopped loading: no request for half a second,
 *  no skeleton, no spinner, fonts in. Returns what never settled, for the
 *  report: a page with a live stream never goes idle and that is not a
 *  failure, but it is worth knowing which pages those are. */
export async function settle(page: Page): Promise<string[]> {
  const unsettled: string[] = [];
  await page
    .waitForLoadState("networkidle", { timeout: 15_000 })
    .catch(() => unsettled.push("network was never idle for 500 ms within 15 s"));
  await page
    .waitForFunction(
      () =>
        document.querySelector('.animate-shimmer, [aria-busy="true"], .animate-spin') === null,
      undefined,
      { timeout: 20_000 },
    )
    .catch(() => unsettled.push("a skeleton or a spinner was still on the page after 20 s"));
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  // Data that arrives after the skeleton left can start one more round of
  // requests (a list, then the details of its first row).
  await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
  return unsettled;
}

