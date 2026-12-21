import { describe, expect, it } from "vitest";

import { restoreFocus, runPr, runState, shortRef, verdictKey } from "./run-helpers";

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
