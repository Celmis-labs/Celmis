import { describe, expect, it, vi } from "vitest";

import {
  DEFAULT_BACKOFF_SECONDS,
  MAX_AUTO_RETRIES,
  type RetryState,
  rateLimitedSentenceKey,
  retryDelay,
  retryRestart,
  retryStep,
  retryWaiting,
  signInHrefFor,
  MAX_AUTO_RETRY_SECONDS,
  autoRetrySeconds,
  classifyError,
  parseRetryAfter,
  retryAfterOf,
  sentenceKey,
  showsRetryButton,
  tickCountdown,
} from "@/components/ui/error-sentence";

const http = (status: number, message = `${status} x`, extra: Record<string, unknown> = {}) =>
  Object.assign(new Error(message), { status }, extra);

describe("classifyError", () => {
  it("maps the statuses the spec names", () => {
    expect(classifyError(http(401)).kind).toBe("unauthorized");
    expect(classifyError(http(403)).kind).toBe("forbidden");
    expect(classifyError(http(404)).kind).toBe("notFound");
    expect(classifyError(http(429)).kind).toBe("rateLimited");
  });

  it("calls a failed fetch a network failure", () => {
    expect(classifyError(new TypeError("Failed to fetch")).kind).toBe("network");
    expect(classifyError(new TypeError("Load failed")).kind).toBe("network");
    expect(classifyError(new Error("NetworkError when attempting to fetch resource")).kind).toBe("network");
  });

  it("calls a 5xx a server problem and anything else other", () => {
    expect(classifyError(http(500)).kind).toBe("server");
    expect(classifyError(http(503)).kind).toBe("server");
    expect(classifyError(http(422)).kind).toBe("other");
    expect(classifyError(new Error("boom")).kind).toBe("other");
    expect(classifyError(undefined).kind).toBe("other");
    expect(classifyError("text").kind).toBe("other");
  });

  it("keeps the technical text for the details", () => {
    expect(classifyError(http(500, "Internal Server Error")).detail).toBe("HTTP 500: Internal Server Error");
    expect(classifyError(new Error("boom")).detail).toBe("boom");
    expect(classifyError(undefined).detail).toBe("");
  });

  it("reads the wait only for a 429", () => {
    expect(classifyError(http(429, "x", { retryAfter: 7 })).retryAfter).toBe(7);
    expect(classifyError(http(500, "x", { retryAfter: 7 })).retryAfter).toBeNull();
  });
});

describe("retry-after", () => {
  const now = Date.parse("2026-01-01T00:00:00Z");

  it("parses seconds and rounds up", () => {
    expect(parseRetryAfter("12")).toBe(12);
    expect(parseRetryAfter(" 1.2 ")).toBe(2);
    expect(parseRetryAfter(5)).toBe(5);
  });

  it("parses an HTTP date relative to now", () => {
    expect(parseRetryAfter("Thu, 01 Jan 2026 00:00:30 GMT", now)).toBe(30);
    expect(parseRetryAfter("Wed, 31 Dec 2025 23:00:00 GMT", now)).toBe(0);
  });

  it("rejects what is not a wait", () => {
    expect(parseRetryAfter("soon")).toBeNull();
    expect(parseRetryAfter("")).toBeNull();
    expect(parseRetryAfter(-3)).toBeNull();
    expect(parseRetryAfter(Number.NaN)).toBeNull();
    expect(parseRetryAfter(null)).toBeNull();
  });

  it("finds it on a Headers object, a plain object or the body", () => {
    expect(retryAfterOf({ headers: new Headers({ "Retry-After": "9" }) })).toBe(9);
    expect(retryAfterOf({ headers: { "retry-after": "4" } })).toBe(4);
    expect(retryAfterOf({ body: { retry_after: 6 } })).toBe(6);
    expect(retryAfterOf({ body: { detail: { retry_after: "8" } } })).toBe(8);
    expect(retryAfterOf({ body: { detail: "Too many" } })).toBeNull();
    expect(retryAfterOf(null)).toBeNull();
  });
});

describe("automatic retry", () => {
  const rate = (extra: Record<string, unknown> = {}) => classifyError(http(429, "x", extra));

  it("uses the server's wait", () => {
    expect(autoRetrySeconds(rate({ retryAfter: 12 }))).toBe(12);
  });

  it("falls back to a fixed backoff when the error names none", () => {
    expect(autoRetrySeconds(rate())).toBe(DEFAULT_BACKOFF_SECONDS);
  });

  it("waits at least a second", () => {
    expect(autoRetrySeconds(rate({ retryAfter: 0 }))).toBe(1);
  });

  it("does not retry by itself when asked to wait too long, or for other failures", () => {
    expect(autoRetrySeconds(rate({ retryAfter: MAX_AUTO_RETRY_SECONDS + 1 }))).toBeNull();
    expect(autoRetrySeconds(classifyError(http(500)))).toBeNull();
    expect(autoRetrySeconds(classifyError(new TypeError("Failed to fetch")))).toBeNull();
  });

  it("counts down to zero and stops there", () => {
    expect(tickCountdown(3)).toBe(2);
    expect(tickCountdown(1)).toBe(0);
    expect(tickCountdown(0)).toBe(0);
  });
});

describe("sentenceKey", () => {
  it("gives every kind a key", () => {
    for (const kind of ["unauthorized", "forbidden", "notFound", "rateLimited", "network", "server", "other"] as const) {
      expect(sentenceKey(kind)).toMatch(/^ui\.frame\.error\./);
    }
  });
});

describe("a TypeError that is not a failed fetch", () => {
  it("is not told as a connectivity problem", () => {
    expect(classifyError(new TypeError("Cannot read properties of null (reading 'x')")).kind).toBe("other");
  });
});

describe("the 429 auto-retry loop", () => {
  /** Drives the steps the way ErrorState's effect does: one timer per step. */
  function run(start: RetryState, onFire: () => void, opts = { counting: true, frozen: false, retrying: false }) {
    let state = start;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const schedule = () => {
      if (!retryWaiting(state, opts)) return;
      timer = setTimeout(() => {
        const next = retryStep(state);
        state = next.state;
        if (next.fire) onFire();
        schedule();
      }, retryDelay(state));
    };
    schedule();
    return {
      get state() { return state; },
      stop: () => { if (timer) clearTimeout(timer); },
      restart: (planned: number | null) => {
        if (timer) clearTimeout(timer);
        state = retryRestart(state, planned);
        schedule();
      },
    };
  }

  it("fires the retry once the countdown reaches zero, not before", () => {
    vi.useFakeTimers();
    const fire = vi.fn();
    const loop = run({ remaining: 3, fired: false, tries: 0 }, fire);
    vi.advanceTimersByTime(3000);
    expect(fire).not.toHaveBeenCalled();
    expect(loop.state.remaining).toBe(0);
    vi.advanceTimersByTime(1);
    expect(fire).toHaveBeenCalledTimes(1);
    expect(loop.state.tries).toBe(1);
    vi.advanceTimersByTime(60_000);
    expect(fire).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });

  it("stops after the allowed number of tries", () => {
    const state: RetryState = { remaining: 0, fired: false, tries: MAX_AUTO_RETRIES - 1 };
    const fired = retryStep(state).state;
    expect(fired.tries).toBe(MAX_AUTO_RETRIES);
    expect(retryWaiting(retryRestart(fired, 5), { counting: true, frozen: false, retrying: false })).toBe(false);
  });

  it("does not run while frozen or while a retry is in flight", () => {
    const s: RetryState = { remaining: 4, fired: false, tries: 0 };
    expect(retryWaiting(s, { counting: true, frozen: true, retrying: false })).toBe(false);
    expect(retryWaiting(s, { counting: true, frozen: false, retrying: true })).toBe(false);
    expect(retryWaiting(s, { counting: false, frozen: false, retrying: false })).toBe(false);
  });

  it("a cleared timer never fires (unmount)", () => {
    vi.useFakeTimers();
    const fire = vi.fn();
    const loop = run({ remaining: 1, fired: false, tries: 0 }, fire);
    loop.stop();
    vi.advanceTimersByTime(10_000);
    expect(fire).not.toHaveBeenCalled();
    vi.useRealTimers();
  });

  it("a new error restarts the countdown and keeps the tries", () => {
    vi.useFakeTimers();
    const fire = vi.fn();
    const loop = run({ remaining: 1, fired: false, tries: 0 }, fire);
    vi.advanceTimersByTime(1001);
    expect(fire).toHaveBeenCalledTimes(1);
    loop.restart(2);
    expect(loop.state).toEqual({ remaining: 2, fired: false, tries: 1 });
    vi.advanceTimersByTime(2001);
    expect(fire).toHaveBeenCalledTimes(2);
    loop.stop();
    vi.useRealTimers();
  });

  it("says the retry is happening at zero and while in flight", () => {
    expect(rateLimitedSentenceKey(5, false)).toBe("ui.frame.error.rateLimited");
    expect(rateLimitedSentenceKey(1, false)).toBe("ui.frame.error.rateLimitedOne");
    expect(rateLimitedSentenceKey(0, false)).toBe("ui.frame.error.rateLimitedRetrying");
    expect(rateLimitedSentenceKey(3, true)).toBe("ui.frame.error.rateLimitedRetrying");
  });
});

describe("signInHrefFor", () => {
  it("brings the person back to the page", () => {
    expect(signInHrefFor("/projects/7")).toBe("/login?next=%2Fprojects%2F7");
  });
  it("falls back to the bare sign-in page for no path, a foreign one, or the login page itself", () => {
    expect(signInHrefFor(null)).toBe("/login");
    expect(signInHrefFor("//evil.example")).toBe("/login");
    expect(signInHrefFor("https://evil.example")).toBe("/login");
    expect(signInHrefFor("/login")).toBe("/login");
  });
});

describe("401 shows only the sign-in action", () => {
  it("hides Retry for unauthorized and keeps it for the rest", () => {
    expect(showsRetryButton("unauthorized")).toBe(false);
    for (const k of ["forbidden", "notFound", "rateLimited", "network", "server", "other"] as const) {
      expect(showsRetryButton(k)).toBe(true);
    }
  });
});

describe("ApiError keeps Retry-After", () => {
  it("is read by retryAfterOf", async () => {
    const { ApiError } = await import("@/lib/api");
    expect(retryAfterOf(new ApiError(429, {}, "slow down", "7"))).toBe(7);
    const e = new ApiError(429, {}, "slow down");
    expect(e.retryAfter).toBeUndefined();
    expect(retryAfterOf(e)).toBeNull();
  });

  it("api() stores the header of a failed response", async () => {
    const { api, ApiError } = await import("@/lib/api");
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("{}", { status: 429, headers: { "Retry-After": "12" } }),
    );
    const err = (await api("/x").catch((e) => e)) as InstanceType<typeof ApiError>;
    spy.mockRestore();
    expect(err).toBeInstanceOf(ApiError);
    expect(err.retryAfter).toBe("12");
    expect(classifyError(err).retryAfter).toBe(12);
  });
});
