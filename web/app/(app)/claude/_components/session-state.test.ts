import { describe, expect, it } from "vitest";

import type { AgentSession } from "@/lib/api";
import {
  absoluteTime, filterSessions, hasOthers, isLive, matchesState, relativeTime, repoName, sessionPill,
  STATE_FILTERS, type SessionFilters,
} from "./session-state";

const session = (over: Partial<AgentSession>): AgentSession => ({
  id: "1", repo_slug: "org-svc", title: "", prompt: "p", status: "done", result: {}, error: null,
  created_at: "2026-12-20T10:00:00Z", updated_at: "2026-12-20T10:00:00Z", ...over,
});

describe("sessionPill", () => {
  it("never draws running in the action colour: it is the blue Running state", () => {
    expect(sessionPill("running")).toEqual({ status: "running", labelKey: "runState.running" });
    expect(sessionPill("queued").status).toBe("queued");
  });
  it("tells a question from a plain pause", () => {
    expect(sessionPill("paused", true)).toEqual({ status: "waiting", labelKey: "runState.waiting" });
    expect(sessionPill("paused", false)).toEqual({ status: "deferred", labelKey: "claude.state.paused" });
  });
  it("names the endings Passed, Failed and Stopped", () => {
    expect(sessionPill("done").labelKey).toBe("runState.passed");
    expect(sessionPill("error").labelKey).toBe("runState.failed");
    expect(sessionPill("cancelled").labelKey).toBe("claude.state.stopped");
  });
});

describe("isLive and matchesState", () => {
  it("counts queued as live and a state filter of running as both", () => {
    expect(isLive("queued")).toBe(true);
    expect(isLive("paused")).toBe(false);
    expect(isLive(undefined)).toBe(false);
    expect(matchesState("queued", "running")).toBe(true);
    expect(matchesState("paused", "running")).toBe(false);
    expect(matchesState("done", "")).toBe(true);
    expect(STATE_FILTERS).toContain("cancelled");
  });
});

describe("repoName", () => {
  it("shows owner/name and falls back to the slug", () => {
    const names = new Map([["org-svc", "org/svc"]]);
    expect(repoName("org-svc", names)).toBe("org/svc");
    expect(repoName("gone", names)).toBe("gone");
  });
});

describe("filterSessions", () => {
  const names = new Map([["org-svc", "org/svc"], ["org-site", "org/site"]]);
  const all = [
    session({ id: "a", title: "Fix webhook retry", repo_slug: "org-svc", status: "running", created_by: "me@x" }),
    session({ id: "b", title: "Bump next", repo_slug: "org-site", status: "done", created_by: "you@x" }),
    session({ id: "c", title: "Refund rounding", repo_slug: "org-svc", repo_slugs: ["org-svc", "org-site"], status: "error", created_by: "me@x" }),
  ];
  const base: SessionFilters = { q: "", repo: "", state: "", who: "", me: "me@x" };
  const ids = (f: Partial<typeof base>) => filterSessions(all, { ...base, ...f }, names).map((s) => s.id);

  it("passes everything with no filter", () => expect(ids({})).toEqual(["a", "b", "c"]));
  it("searches the title, the repository's owner/name and the author", () => {
    expect(ids({ q: "webhook" })).toEqual(["a"]);
    expect(ids({ q: "org/site" })).toEqual(["b"]);
    expect(ids({ q: "YOU@" })).toEqual(["b"]);
  });
  it("filters by any repository of the session", () => expect(ids({ repo: "org-site" })).toEqual(["b", "c"]));
  it("filters by state", () => expect(ids({ state: "error" })).toEqual(["c"]));
  it("keeps only my sessions on Mine, and everything otherwise", () => {
    expect(ids({ who: "mine" })).toEqual(["a", "c"]);
    expect(ids({ who: "everyone" })).toEqual(["a", "b", "c"]);
    expect(ids({ who: "mine", me: null })).toEqual(["a", "b", "c"]);
  });
});

describe("hasOthers", () => {
  it("offers Mine | Everyone's only when somebody else's session is in the list", () => {
    expect(hasOthers([session({ created_by: "me@x" })], "me@x")).toBe(false);
    expect(hasOthers([session({ created_by: "me@x" }), session({ created_by: "you@x" })], "me@x")).toBe(true);
    expect(hasOthers([session({ created_by: "you@x" })], null)).toBe(false);
  });
});

describe("relativeTime and absoluteTime", () => {
  const now = new Date("2026-12-21T12:00:00Z").getTime();
  it("speaks in the interface language", () => {
    expect(relativeTime("2026-12-21T11:58:00Z", "en", now)).toMatch(/2 min/);
    expect(relativeTime("2026-12-21T11:58:00Z", "uk", now)).toMatch(/2\s*хв/);
    expect(relativeTime("2026-12-19T12:00:00Z", "en", now)).toMatch(/2 days ago/);
  });
  it("is empty for a missing or broken time", () => {
    expect(relativeTime("", "en", now)).toBe("");
    expect(relativeTime("nope", "en", now)).toBe("");
    expect(absoluteTime("", "en")).toBe("");
  });
  it("writes a full date for the tooltip", () => {
    expect(absoluteTime("2026-12-21T12:00:00Z", "en")).toMatch(/2026/);
  });
});
