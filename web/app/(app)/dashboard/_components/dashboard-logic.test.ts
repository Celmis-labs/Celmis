import { describe, expect, it } from "vitest";

import type { ReviewRunOut } from "@/lib/api";
import {
  pickWaitingRuns, prParts, runPill, runsWithinDays, summaryLine, waitingKind,
} from "./dashboard-logic";

const run = (o: Partial<ReviewRunOut>): ReviewRunOut => ({
  id: "r", pr_ref: "github:acme/api#1", verdict: "approve", findings_count: 0,
  critical: 0, error: 0, warning: 0, info: 0, cross_repo_callers: 0, posted: false,
  started_at: "2026-12-20T10:00:00Z", elapsed_seconds: null, summary: "", ...o,
});

describe("waitingKind", () => {
  it("a failed or errored run waits for a person", () => {
    expect(waitingKind(run({ status: "failed" }))).toBe("failed");
    expect(waitingKind(run({ status: "error" }))).toBe("failed");
  });
  it("a partial run that lost agents is a failure, a partial one that did not is not", () => {
    expect(waitingKind(run({ status: "partial", agents_failed: ["security"] }))).toBe("failed");
    expect(waitingKind(run({ status: "partial", agents_failed: [] }))).toBeNull();
  });
  it("requested changes wait once the run has finished, not while it runs", () => {
    expect(waitingKind(run({ verdict: "changes", status: "complete" }))).toBe("changes");
    expect(waitingKind(run({ verdict: "request_changes" }))).toBe("changes");
    expect(waitingKind(run({ verdict: "changes", status: "running" }))).toBeNull();
  });
  it("an approval waits for nobody", () => {
    expect(waitingKind(run({ verdict: "approve", status: "complete" }))).toBeNull();
  });
});

describe("pickWaitingRuns", () => {
  it("keeps one run per pull request, the newest, and stops at the limit", () => {
    const runs = [
      run({ id: "new", pr_ref: "a#1", verdict: "approve" }),
      run({ id: "old", pr_ref: "a#1", verdict: "changes" }),
      run({ id: "b", pr_ref: "a#2", verdict: "changes" }),
      run({ id: "c", pr_ref: "a#3", status: "failed" }),
    ];
    const got = pickWaitingRuns(runs, 2);
    expect(got.map((g) => g.run.id)).toEqual(["b", "c"]);
  });
});

describe("runsWithinDays", () => {
  it("counts the runs inside the window", () => {
    const now = Date.parse("2026-12-21T00:00:00Z");
    const runs = [
      run({ started_at: "2026-12-20T10:00:00Z" }),
      run({ started_at: "2026-12-10T10:00:00Z" }),
      run({ started_at: "nonsense" }),
    ];
    expect(runsWithinDays(runs, 7, now)).toBe(1);
  });
});

describe("prParts", () => {
  it("reads the fields when there are, the reference when there are not", () => {
    expect(prParts({ pr_ref: "x", pr_repo: "acme/api", pr_number: 6 })).toEqual({ repo: "acme/api", number: 6 });
    expect(prParts({ pr_ref: "github:acme/api#6" })).toEqual({ repo: "acme/api", number: 6 });
    expect(prParts({ pr_ref: "" })).toEqual({ repo: "", number: null });
  });
});

describe("runPill", () => {
  it("says the lifecycle before the verdict", () => {
    expect(runPill(run({ status: "failed", verdict: "approve" })).status).toBe("failed");
    expect(runPill(run({ status: "running" })).status).toBe("running");
  });
  it("maps each verdict to a word and a state", () => {
    expect(runPill(run({ verdict: "approve" }))).toEqual({ status: "success", label: "dashboard.verdict.approve" });
    expect(runPill(run({ verdict: "changes" })).status).toBe("waiting");
    expect(runPill(run({ verdict: "comment" })).label).toBe("dashboard.verdict.comment");
    expect(runPill(run({ verdict: "skipped" })).status).toBe("skipped");
  });
});

describe("summaryLine", () => {
  it("takes the first non-empty line, strips markdown marks and cuts long ones", () => {
    expect(summaryLine("\n## Fixes retry\nmore")).toBe("Fixes retry");
    expect(summaryLine("x".repeat(200), 20)).toHaveLength(20);
    expect(summaryLine(null)).toBe("");
  });
});
