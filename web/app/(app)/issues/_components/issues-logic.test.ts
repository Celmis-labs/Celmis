import { describe, expect, it } from "vitest";

import {
  age, bulkTargets, fileLabel, ratePercent, showRepoColumn, statusTargets, toScope, toSort, toStatus,
} from "./issues-logic";

describe("filters from the URL", () => {
  it("accepts only known values", () => {
    expect(toStatus("fixed")).toBe("fixed");
    expect(toStatus("all")).toBe("");
    expect(toStatus("")).toBe("");
    expect(toScope("backlog")).toBe("backlog");
    expect(toScope("x")).toBe("");
    expect(toSort("severity")).toBe("severity");
    expect(toSort("x")).toBe("newest");
  });
});

describe("statusTargets", () => {
  it("offers every other state, never the current one", () => {
    expect(statusTargets("open")).toEqual(["fixed", "dismissed", "resolved"]);
    expect(statusTargets("dismissed")).toEqual(["open", "fixed", "resolved"]);
  });
});

describe("age", () => {
  const now = Date.parse("2026-12-20T12:00:00Z");
  it("is short", () => {
    expect(age("2026-12-20T11:48:00Z", now)).toBe("12m");
    expect(age("2026-12-20T07:00:00Z", now)).toBe("5h");
    expect(age("2026-10-27T12:00:00Z", now)).toBe("54d");
    expect(age("2026-12-20T07:00:00Z", now, (u, n) => `${n} ${u}-x`)).toBe("5 h-x");
  });
  it("is a dash for the future or nonsense", () => {
    expect(age("2027-01-01T00:00:00Z", now)).toBe("—");
    expect(age("not a date", now)).toBe("—");
  });
});

describe("fileLabel, ratePercent, showRepoColumn", () => {
  it("shows the file name and line", () => {
    expect(fileLabel("src/billing/refunds.py", 13)).toBe("refunds.py:13");
    expect(fileLabel("refunds.py", null)).toBe("refunds.py");
  });
  it("has no rate until something was decided", () => {
    expect(ratePercent(null)).toBeNull();
    expect(ratePercent(undefined)).toBeNull();
    expect(ratePercent(0)).toBe("0%");
    expect(ratePercent(0.456)).toBe("46%");
  });
  it("hides the repository when it tells nothing", () => {
    expect(showRepoColumn("", ["a/b", "a/b"])).toBe(false);
    expect(showRepoColumn("", ["a/b", "c/d"])).toBe(true);
    expect(showRepoColumn("a/b", ["a/b", "c/d"])).toBe(false);
  });
});

describe("bulkTargets", () => {
  it("skips rows already in the target state and rows not selected", () => {
    const rows = [
      { id: "1", status: "open" as const },
      { id: "2", status: "dismissed" as const },
      { id: "3", status: "open" as const },
    ];
    expect(bulkTargets(rows, ["1", "2"], "dismissed")).toEqual(["1"]);
    expect(bulkTargets(rows, [], "open")).toEqual([]);
  });
});
