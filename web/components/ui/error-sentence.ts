/**
 * What went wrong, said to a person.
 *
 * `ErrorState` shows one human sentence per kind of failure and keeps the
 * technical text behind "Show details". The mapping lives here, in plain
 * functions, so it can be tested without a browser.
 *
 * The error is read by shape, not by class: `ApiError` (lib/api.ts) carries
 * `status`, `body` and `message`; a failed `fetch` is a `TypeError`. Nothing
 * here imports api.ts, so a different client with the same shape works too.
 */

export type ErrorKind =
  | "unauthorized"   // 401: the session is gone
  | "forbidden"      // 403: shown as LockedState
  | "notFound"       // 404: shown as NotFound
  | "rateLimited"    // 429: retried on its own
  | "network"        // no answer at all
  | "server"         // 5xx
  | "other";

export interface ErrorInfo {
  kind: ErrorKind;
  /** HTTP status, or null when there was no answer. */
  status: number | null;
  /** Seconds the server asked us to wait (429 only), or null. */
  retryAfter: number | null;
  /** The technical text for "Show details". */
  detail: string;
}

/** Wait used when a 429 does not say how long. */
export const DEFAULT_BACKOFF_SECONDS = 10;
/** A server that asks for longer than this is not retried automatically:
 *  a countdown of minutes is a page that looks stuck. */
export const MAX_AUTO_RETRY_SECONDS = 120;
/** Automatic retries before the page stops and leaves the button. */
export const MAX_AUTO_RETRIES = 5;

const NETWORK_MESSAGE = /failed to fetch|networkerror|load failed|network request failed|fetch failed|network error/i;

function record(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : null;
}

function headerValue(headers: unknown, name: string): string | null {
  if (!headers) return null;
  const h = record(headers);
  if (!h) return null;
  if (typeof h.get === "function") {
    const v = (h.get as (n: string) => unknown).call(headers, name);
    return typeof v === "string" ? v : null;
  }
  for (const key of Object.keys(h)) {
    if (key.toLowerCase() === name.toLowerCase()) {
      const v = h[key];
      return typeof v === "string" || typeof v === "number" ? String(v) : null;
    }
  }
  return null;
}

/** A `Retry-After` value as whole seconds from `now`: delta-seconds or an
 *  HTTP date. Anything else is null. */
export function parseRetryAfter(value: unknown, now: number = Date.now()): number | null {
  if (typeof value === "number") {
    return Number.isFinite(value) && value >= 0 ? Math.ceil(value) : null;
  }
  if (typeof value !== "string") return null;
  const text = value.trim();
  if (!text) return null;
  if (/^\d+(\.\d+)?$/.test(text)) return Math.ceil(Number(text));
  const at = Date.parse(text);
  if (Number.isNaN(at)) return null;
  return Math.max(0, Math.ceil((at - now) / 1000));
}

/** The wait a 429 asked for. Looks at, in order: a `retryAfter` field, a
 *  `headers` field (Headers or a plain object), and the response body
 *  (`retry_after` / `retryAfter`, also inside `detail`). */
export function retryAfterOf(err: unknown, now: number = Date.now()): number | null {
  const e = record(err);
  if (!e) return null;
  const direct = parseRetryAfter(e.retryAfter, now);
  if (direct !== null) return direct;
  const fromHeader = parseRetryAfter(headerValue(e.headers, "retry-after"), now);
  if (fromHeader !== null) return fromHeader;
  const body = record(e.body);
  if (body) {
    const own = parseRetryAfter(body.retry_after ?? body.retryAfter, now);
    if (own !== null) return own;
    const detail = record(body.detail);
    if (detail) return parseRetryAfter(detail.retry_after ?? detail.retryAfter, now);
  }
  return null;
}

function statusOf(err: unknown): number | null {
  const e = record(err);
  return e && typeof e.status === "number" && Number.isFinite(e.status) ? e.status : null;
}

function messageOf(err: unknown): string {
  if (err instanceof Error) return err.message;
  if (typeof err === "string") return err;
  const e = record(err);
  return e && typeof e.message === "string" ? e.message : "";
}

/** Sort a failure into a kind and keep what a developer would want to see. */
export function classifyError(err: unknown, now: number = Date.now()): ErrorInfo {
  const status = statusOf(err);
  const message = messageOf(err).trim();
  const detail = [status ? `HTTP ${status}` : "", message].filter(Boolean).join(": ");

  let kind: ErrorKind = "other";
  if (status === 401) kind = "unauthorized";
  else if (status === 403) kind = "forbidden";
  else if (status === 404) kind = "notFound";
  else if (status === 429) kind = "rateLimited";
  else if (status !== null && status >= 500) kind = "server";
  else if (status === null || status === 0) {
    // A message that looks like a failed fetch. A bare TypeError is not
    // enough: a null dereference in a queryFn is a TypeError too, and it is
    // not a connectivity problem.
    if (NETWORK_MESSAGE.test(message)) kind = "network";
  }

  return {
    kind,
    status: status || null,
    retryAfter: kind === "rateLimited" ? retryAfterOf(err, now) : null,
    detail,
  };
}

/** Seconds to count down before the automatic retry, or null when the page
 *  should not retry by itself (not a 429, or asked to wait too long). */
export function autoRetrySeconds(info: ErrorInfo): number | null {
  if (info.kind !== "rateLimited") return null;
  const wait = info.retryAfter ?? DEFAULT_BACKOFF_SECONDS;
  if (wait > MAX_AUTO_RETRY_SECONDS) return null;
  return Math.max(1, wait);
}

/** One tick of the countdown. Never below zero. */
export function tickCountdown(remaining: number): number {
  return Math.max(0, remaining - 1);
}

/** The i18n key of the sentence for a kind (`ui.frame.error.*`). 403 and 404
 *  have their own components; their keys are the fallback if one is asked. */
export function sentenceKey(kind: ErrorKind): string {
  switch (kind) {
    case "unauthorized": return "ui.frame.error.unauthorized";
    case "rateLimited": return "ui.frame.error.rateLimitedPaused";
    case "network": return "ui.frame.error.network";
    case "server": return "ui.frame.error.server";
    case "forbidden": return "ui.frame.error.forbidden";
    case "notFound": return "ui.frame.error.notFound";
    default: return "ui.frame.error.generic";
  }
}

/** A 401 offers only "Sign in again": retrying a request with a dead session
 *  cannot work. */
export function showsRetryButton(kind: ErrorKind): boolean {
  return kind !== "unauthorized";
}

/** State of the 429 auto-retry: seconds left, whether the retry has been
 *  fired for the current error, and how many automatic retries were made. */
export interface RetryState {
  remaining: number;
  fired: boolean;
  tries: number;
}

/** A new error (re)starts the countdown; the number of tries is kept, so a
 *  server that keeps answering 429 is given up on after MAX_AUTO_RETRIES. */
export function retryRestart(state: RetryState, planned: number | null): RetryState {
  return { remaining: planned ?? 0, fired: false, tries: state.tries };
}

/** Is a timer wanted? Not while frozen, while a retry is in flight, after
 *  the retry fired, or once the tries are used up. */
export function retryWaiting(state: RetryState, opts: { counting: boolean; frozen: boolean; retrying: boolean }): boolean {
  return opts.counting && !opts.frozen && !opts.retrying && !state.fired && state.tries < MAX_AUTO_RETRIES;
}

/** Milliseconds until the next step: a second per tick, none to fire. */
export function retryDelay(state: RetryState): number {
  return state.remaining <= 0 ? 0 : 1000;
}

/** One step of the timer: tick down, or at zero fire the retry. */
export function retryStep(state: RetryState): { state: RetryState; fire: boolean } {
  if (state.remaining <= 0) {
    return { state: { ...state, fired: true, tries: state.tries + 1 }, fire: true };
  }
  return { state: { ...state, remaining: tickCountdown(state.remaining) }, fire: false };
}

/** The sentence says "in N seconds" only while there is a countdown to show:
 *  at zero, or while the retry runs, it says the retry is happening. */
export function rateLimitedSentenceKey(remaining: number, retrying: boolean): string {
  if (retrying || remaining <= 0) return "ui.frame.error.rateLimitedRetrying";
  return remaining === 1 ? "ui.frame.error.rateLimitedOne" : "ui.frame.error.rateLimited";
}

/** Where "Sign in" leads: the sign-in page, told to bring the person back to
 *  `path`. Only an in-app path is passed on (see lib/in-app-href.ts). */
export function signInHrefFor(path: string | null | undefined, loginPath = "/login"): string {
  if (!path || !path.startsWith("/") || path.startsWith("//") || path.startsWith("/\\")) return loginPath;
  if (path === loginPath || path.startsWith(`${loginPath}?`)) return loginPath;
  return `${loginPath}?next=${encodeURIComponent(path)}`;
}
