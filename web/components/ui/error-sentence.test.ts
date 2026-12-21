import { describe, expect, it } from "vitest";

import {
  DEFAULT_BACKOFF_SECONDS,
  MAX_AUTO_RETRY_SECONDS,
  autoRetrySeconds,
  classifyError,
  parseRetryAfter,
  retryAfterOf,
  sentenceKey,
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
