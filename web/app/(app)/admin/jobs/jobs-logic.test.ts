import { describe, expect, it } from "vitest";

import {
  JOB_STATES,
  KNOWN_KINDS,
  STATE_PILL,
  canRetry,
  canStop,
  errorLine,
  focusTargetAfter,
  neighborAfterRemoval,
  panelActions,
  formatWhen,
  hasNarrowing,
  isRedacted,
  searchFields,
  statusesToPoll,
  VIEW_EMPTY_KEY,
  humanizeKind,
  jobRepository,
  kindOptions,
  matchesSearch,
  mergeJobs,
  paginate,
  parsePage,
  parseView,
  readableSlug,
  repoFilterValue,
  repoFromUrl,
  resolveSelection,
  statusesToFetch,
  viewCount,
  viewOfState,
} from "./jobs-logic";

describe("views", () => {
  it("parses the five views and falls back to All", () => {
    expect(["active", "failed", "dead", "done", "all"].map(parseView)).toEqual(["active", "failed", "dead", "done", "all"]);
    expect(parseView("")).toBe("all");
    expect(parseView("running")).toBe("all");
    expect(parseView(null)).toBe("all");
  });

  it("puts every one of the seven states in a view", () => {
    expect(JOB_STATES).toHaveLength(7);
    expect(viewOfState("pending")).toBe("active");
    expect(viewOfState("deferred")).toBe("active");
    expect(viewOfState("running")).toBe("active");
    expect(viewOfState("failed")).toBe("failed");
    expect(viewOfState("dead")).toBe("dead");
    expect(viewOfState("completed")).toBe("done");
    expect(viewOfState("cancelled")).toBe("all");
  });

  it("moves to the state's view when the URL names a state outside its view", () => {
    expect(resolveSelection("done", "failed")).toEqual({ view: "failed", state: "failed" });
    expect(resolveSelection("active", "running")).toEqual({ view: "active", state: "running" });
    expect(resolveSelection("all", "cancelled")).toEqual({ view: "all", state: "cancelled" });
    expect(resolveSelection("failed", "bogus")).toEqual({ view: "failed", state: null });
  });

  it("asks the API once per state of the view, or once for everything", () => {
    expect(statusesToFetch("active", null)).toEqual(["pending", "deferred", "running"]);
    expect(statusesToFetch("dead", null)).toEqual(["dead"]);
    expect(statusesToFetch("all", null)).toEqual([undefined]);
    expect(statusesToFetch("active", "running")).toEqual(["running"]);
  });

  it("counts a view from the stats, ignoring junk", () => {
    const stats = { pending: 2, deferred: 1, running: 3, completed: 10, failed: 4, cancelled: 1, dead: 5, other: 99 };
    expect(viewCount(stats, "active")).toBe(6);
    expect(viewCount(stats, "done")).toBe(10);
    expect(viewCount(stats, "all")).toBe(26);
    expect(viewCount(undefined, "failed")).toBe(0);
    expect(viewCount({ failed: Number.NaN }, "failed")).toBe(0);
  });
});

describe("state pill", () => {
  it("draws running as running, dead as failed with its own word, deferred as queued", () => {
    expect(STATE_PILL.running.status).toBe("running");
    expect(STATE_PILL.dead).toEqual({ status: "failed", labelKey: "admin.jobs.stateDead" });
    expect(STATE_PILL.deferred.status).toBe("queued");
    expect(STATE_PILL.completed.labelKey).toBe("runState.passed");
  });
});

describe("actions", () => {
  it("keeps the old rules for Stop and Retry", () => {
    expect(JOB_STATES.filter(canStop)).toEqual(["deferred", "running"]);
    expect(JOB_STATES.filter(canRetry)).toEqual(["deferred", "failed", "cancelled", "dead"]);
  });
});

describe("kind", () => {
  it("knows the server's kinds", () => {
    expect(KNOWN_KINDS).toContain("index_repo");
    expect(KNOWN_KINDS).toContain("review");
  });

  it("makes an unknown kind readable", () => {
    expect(humanizeKind("frobnicate_widgets")).toBe("Frobnicate widgets");
    expect(humanizeKind("x")).toBe("X");
    expect(humanizeKind("__")).toBe("__");
  });

  it("offers known, seen and current kinds, sorted by name, once each", () => {
    const opts = kindOptions(["zzz_custom", "review"], "current_one", (k) => k);
    const values = opts.map((o) => o.value);
    expect(values).toContain("zzz_custom");
    expect(values).toContain("current_one");
    expect(values.filter((v) => v === "review")).toHaveLength(1);
    expect(values).toEqual([...values].sort());
  });
});

describe("repository", () => {
  it("prefers owner/name from the payload", () => {
    expect(jobRepository({ repo: "acme/site", repo_slug: "github_acme-site" })).toEqual({ type: "one", name: "acme/site" });
  });

  it("reads owner/name out of a repository URL", () => {
    expect(repoFromUrl("https://github.com/acme/site.git")).toBe("acme/site");
    expect(repoFromUrl("https://gitlab.example.com/group/sub/repo")).toBe("group/sub/repo");
    expect(repoFromUrl("git@github.com:acme/site.git")).toBe("acme/site");
    expect(repoFromUrl("not a url")).toBeNull();
    expect(jobRepository({ repo_url: "https://github.com/acme/api", repo_slug: "github_acme-api" })).toEqual({ type: "one", name: "acme/api" });
  });

  it("falls back to the slug without its provider prefix", () => {
    expect(readableSlug("github_acme-site")).toBe("acme-site");
    expect(readableSlug("acme-site")).toBe("acme-site");
    expect(jobRepository({ repo_slug: "gitlab_grp-repo" })).toEqual({ type: "one", name: "grp-repo" });
  });

  it("counts several repositories and names a group", () => {
    expect(jobRepository({ repo_slugs: ["a", "b", "c"] })).toEqual({ type: "many", count: 3 });
    expect(jobRepository({ repo_slugs: ["github_a-b"] })).toEqual({ type: "one", name: "a-b" });
    expect(jobRepository({ group_name: "payments" })).toEqual({ type: "group", name: "payments" });
    expect(jobRepository({ repo_slugs: null, workspace_id: "w" })).toEqual({ type: "none" });
    expect(jobRepository(null)).toEqual({ type: "none" });
  });

  it("filters only on a single repository or a group", () => {
    expect(repoFilterValue({ type: "one", name: "acme/site" })).toBe("acme/site");
    expect(repoFilterValue({ type: "group", name: "g" })).toBe("g");
    expect(repoFilterValue({ type: "many", count: 2 })).toBeNull();
    expect(repoFilterValue({ type: "none" })).toBeNull();
  });
});

describe("errorLine", () => {
  it("takes the last non-empty line and cuts it", () => {
    expect(errorLine("Traceback\n  File x\nRuntimeError: clone failed\n\n")).toBe("RuntimeError: clone failed");
    expect(errorLine("a".repeat(300), 10)).toBe(`${"a".repeat(9)}…`);
    expect(errorLine("")).toBeNull();
    expect(errorLine(null)).toBeNull();
    expect(errorLine("\n  \n")).toBeNull();
  });
});

describe("list", () => {
  it("merges per-state lists, once per job, latest first", () => {
    const a = [{ id: "1", next_run_at: "2026-01-01" }, { id: "2", next_run_at: "2026-01-03" }];
    const b = [{ id: "3", next_run_at: "2026-01-02" }, { id: "1", next_run_at: "2026-01-01" }];
    expect(mergeJobs([a, b]).map((j) => j.id)).toEqual(["2", "3", "1"]);
    expect(mergeJobs([a]).map((j) => j.id)).toEqual(["1", "2"]);
    expect(mergeJobs([undefined, b]).map((j) => j.id)).toEqual(["3", "1"]);
  });

  it("searches case-insensitively over the given fields", () => {
    expect(matchesSearch(["Index repository", null, "acme/site"], "ACME")).toBe(true);
    expect(matchesSearch(["Index repository"], "review")).toBe(false);
    expect(matchesSearch([], "  ")).toBe(true);
  });

  it("pages and clamps", () => {
    const rows = Array.from({ length: 120 }, (_, i) => i);
    expect(paginate(rows, 1)).toMatchObject({ from: 1, to: 50, total: 120, hasPrevious: false, hasNext: true });
    expect(paginate(rows, 3)).toMatchObject({ from: 101, to: 120, hasNext: false, hasPrevious: true });
    expect(paginate(rows, 9).page).toBe(3);
    expect(paginate([], 1)).toMatchObject({ from: 0, to: 0, total: 0, hasNext: false });
    expect(parsePage("2")).toBe(2);
    expect(parsePage("0")).toBe(1);
    expect(parsePage("x")).toBe(1);
  });
});

describe("polling", () => {
  it("asks for everything until the counts are known", () => {
    expect(statusesToPoll(["pending", "deferred", "running"], undefined)).toEqual(["pending", "deferred", "running"]);
  });

  it("skips states the counts say are empty", () => {
    const stats = { pending: 0, deferred: 0, running: 2 };
    expect(statusesToPoll(["pending", "deferred", "running"], stats)).toEqual(["running"]);
    expect(statusesToPoll(["failed"], stats)).toEqual([]);
    expect(statusesToPoll([undefined], stats)).toEqual([undefined]);
    expect(statusesToPoll([undefined], {})).toEqual([]);
  });
});

describe("member view", () => {
  it("hides for a member and while the role loads, not for admins", () => {
    expect(isRedacted(false, false)).toBe(true);
    expect(isRedacted(undefined, false)).toBe(true);
    expect(isRedacted(true, false)).toBe(false);
    expect(isRedacted(false, true)).toBe(false);
  });

  it("does not search hidden fields", () => {
    const job = { kind: "index_repo_full", last_error: null, dedup_key: "index_full:ws:github_octocat-Hello-World", id: "j1", enqueued_by: null };
    expect(matchesSearch(searchFields(job, "Full repository index", "—", true), "octocat")).toBe(false);
    expect(matchesSearch(searchFields(job, "Full repository index", "—", false), "octocat")).toBe(true);
  });
});

describe("empty list", () => {
  it("treats a view alone as no narrowing", () => {
    expect(hasNarrowing({ state: null, kind: "", repo: "", query: " " })).toBe(false);
    expect(hasNarrowing({ state: "failed", kind: "", repo: "", query: "" })).toBe(true);
    expect(hasNarrowing({ state: null, kind: "", repo: "", query: "x" })).toBe(true);
  });

  it("has a sentence per view", () => {
    expect(Object.keys(VIEW_EMPTY_KEY).sort()).toEqual(["active", "all", "dead", "done", "failed"]);
  });
});

describe("formatWhen", () => {
  it("uses the given locale", () => {
    const iso = "2026-03-04T05:06:00Z";
    expect(formatWhen(iso, "uk")).toBe(new Date(iso).toLocaleString("uk", { dateStyle: "short", timeStyle: "short" }));
    expect(formatWhen(null, "en")).toBe("—");
    expect(formatWhen("nope", "en")).toBe("nope");
  });
});

describe("focus after an action", () => {
  it("lists the panel actions per state", () => {
    expect(panelActions("running")).toEqual(["remove", "stop"]);
    expect(panelActions("deferred")).toEqual(["remove", "stop", "retry"]);
    expect(panelActions("failed")).toEqual(["remove", "retry"]);
    expect(panelActions("completed")).toEqual(["remove"]);
  });

  it("keeps the pressed action, else the next one, else Remove", () => {
    expect(focusTargetAfter("retry", ["remove", "retry"])).toBe("retry");
    expect(focusTargetAfter("retry", ["remove", "stop"])).toBe("stop");
    expect(focusTargetAfter("stop", ["remove"])).toBe("remove");
  });

  it("picks the next row, else the previous, else none", () => {
    expect(neighborAfterRemoval(["a", "b", "c"], "b")).toBe("c");
    expect(neighborAfterRemoval(["a", "b", "c"], "c")).toBe("b");
    expect(neighborAfterRemoval(["a"], "a")).toBeNull();
    expect(neighborAfterRemoval(["a"], "x")).toBeNull();
  });
});
