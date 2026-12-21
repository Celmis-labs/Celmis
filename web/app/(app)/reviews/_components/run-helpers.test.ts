import { describe, expect, it } from "vitest";

import { looksLikePrRef, noFindingsKey, restoreFocus, runPr, runState, shortRef, verdictKey } from "./run-helpers";

describe("run helpers", () => {
  it("reads the pull request from the reference when the columns are empty", () => {
    expect(runPr({ pr_ref: "github:acme/sandbox#6" } as never)).toEqual(
      { provider: "github", repo: "acme/sandbox", number: 6 },
    );
    expect(shortRef(runPr({ pr_ref: "github:acme/sandbox#6" } as never), "x")).toBe("sandbox#6");
    expect(runPr({ pr_ref: "https://gitlab.com/g/p/-/merge_requests/17" } as never).number).toBe(17);
  });

  it("prefers the run's own columns", () => {
    expect(runPr({ pr_ref: "?", pr_provider: "github", pr_repo: "a/b", pr_number: 2 } as never))
      .toEqual({ provider: "github", repo: "a/b", number: 2 });
  });

  it("folds error into failed, and gives a verdict only to a run that reviewed", () => {
    expect(runState({ status: "error", verdict: "x" })).toBe("failed");
    expect(verdictKey({ status: "complete", verdict: "request_changes" })).toBe("reviews.verdict.changes");
    expect(verdictKey({ status: "running", verdict: "running" })).toBeNull();
    expect(verdictKey({ status: "failed", verdict: "comment" })).toBeNull();
    expect(verdictKey({ status: undefined, verdict: "approve" })).toBe("reviews.verdict.approve");
  });

  it("hands focus back to the element that opened a dialog, if it is still there", () => {
    const calls: string[] = [];
    const trigger = { isConnected: true, focus: () => calls.push("focus") };
    const e = { preventDefault: () => calls.push("prevent") };
    restoreFocus(trigger)(e);
    expect(calls).toEqual(["prevent", "focus"]);

    calls.length = 0;
    restoreFocus({ ...trigger, isConnected: false })(e);
    restoreFocus(null)(e);
    expect(calls).toEqual([]);
  });
});

describe("noFindingsKey", () => {
  it("says a failed or skipped run never looked, not that findings are coming", () => {
    expect(noFindingsKey("failed")).toBe("reviews.run.noFindingsFailed");
    expect(noFindingsKey("skipped")).toBe("reviews.run.noFindingsSkipped");
  });
  it("says a finished run found nothing and a running one is not done", () => {
    expect(noFindingsKey("complete")).toBe("reviews.noFindings");
    expect(noFindingsKey("partial")).toBe("reviews.noFindings");
    expect(noFindingsKey("running")).toBe("reviews.run.noFindingsYet");
  });
});

describe("looksLikePrRef", () => {
  it("accepts the shorthand and pull request links", () => {
    expect(looksLikePrRef("github:acme/api#42")).toBe(true);
    expect(looksLikePrRef("gitlab:group/sub/repo#7")).toBe(true);
    expect(looksLikePrRef("https://github.com/acme/api/pull/42")).toBe(true);
    expect(looksLikePrRef("https://gitlab.com/g/p/-/merge_requests/17")).toBe(true);
    expect(looksLikePrRef("https://git.corp.example/g/p/-/merge_requests/17/diffs")).toBe(true);
    expect(looksLikePrRef("https://bitbucket.org/acme/api/pull-requests/3")).toBe(true);
  });
  it("refuses text that is neither", () => {
    expect(looksLikePrRef("not a url")).toBe(false);
    expect(looksLikePrRef("github:acme/api")).toBe(false);
    expect(looksLikePrRef("https://github.com/acme/api")).toBe(false);
    expect(looksLikePrRef("")).toBe(false);
  });
});
