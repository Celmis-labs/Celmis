// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.
import { describe, expect, it } from "vitest";

import { PLAN_COMMENTS_MAX, endedWith, planCommentBatch, planLines } from "./factory-api";

const PLAN = "1. Make the fetch retry twice.\n\n## Files\n\n- `app.py`\n- tests/test_app.py";

describe("planCommentBatch", () => {
  it("sends every written comment once, in line order, quoting its line", () => {
    expect(planCommentBatch(PLAN, { 6: "Name the new test.", 1: " Three times. " })).toEqual([
      { quote: "1. Make the fetch retry twice.", line: 1, text: "Three times." },
      { quote: "- tests/test_app.py", line: 6, text: "Name the new test." },
    ]);
  });

  it("leaves out empty drafts and lines the plan does not have", () => {
    expect(planCommentBatch(PLAN, { 2: "  ", 0: "x", 99: "y" })).toEqual([]);
  });

  it("stops at the server's ceiling", () => {
    const many = Object.fromEntries(Array.from({ length: 80 }, (_, i) => [i + 1, "c"]));
    const long = Array.from({ length: 80 }, (_, i) => `line ${i + 1}`).join("\n");
    expect(planCommentBatch(long, many)).toHaveLength(PLAN_COMMENTS_MAX);
  });
});

describe("planLines", () => {
  it("makes no empty last lines of the newlines at the plan's end", () => {
    expect(planLines("1. One.\n2. Two.\n")).toEqual(["1. One.", "2. Two."]);
    expect(planLines("1. One.\n\n2. Two.\n\n")).toEqual(["1. One.", "", "2. Two."]);
    expect(planCommentBatch("1. One.\n2. Two.\n", { 3: "nothing here" })).toEqual([]);
  });
});

describe("endedWith", () => {
  it("gives the reason only when the answered task has ended", () => {
    expect(endedWith({ status: "failed", status_reason: "no repository" })).toBe("no repository");
    expect(endedWith({ status: "cancelled", status_reason: "" })).toBe("");
    expect(endedWith({ status: "planning", status_reason: "" })).toBeNull();
  });
});
