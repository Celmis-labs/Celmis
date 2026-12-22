import { describe, expect, it } from "vitest";

import { branchLabel, canPause, lastReviewKind, neighbour, tileValue, toBucket, toPrNumber } from "./pr-logic";

describe("tileValue", () => {
  it("never reads as a lower bound of zero", () => {
    expect(tileValue(0, { partial: true })).toBe("—");
    expect(tileValue(3, { partial: true })).toBe("≥3");
    expect(tileValue(0)).toBe("0");
    expect(tileValue(7)).toBe("7");
  });
  it("is a dash while the count is unknown", () => {
    expect(tileValue(undefined)).toBe("—");
    expect(tileValue(undefined, { partial: true })).toBe("—");
  });
});

describe("toBucket", () => {
  it("keeps the three buckets and drops anything else", () => {
    expect(toBucket("awaiting")).toBe("awaiting");
    expect(toBucket("attention")).toBe("attention");
    expect(toBucket("reviewed_today")).toBe("reviewed_today");
    expect(toBucket("nope")).toBe("");
    expect(toBucket("")).toBe("");
  });
});

describe("toPrNumber", () => {
  it("reads one pull request's number", () => {
    expect(toPrNumber("42")).toBe(42);
    expect(toPrNumber("1")).toBe(1);
  });
  it("reads no number from one that is not a whole number above zero", () => {
    for (const raw of ["", "0", "-1", "4.2", "x", "042", "#42", "99999999999999999999"]) {
      expect(toPrNumber(raw), raw).toBeNull();
    }
  });
});

describe("lastReviewKind and canPause", () => {
  it("tells awaiting, none and a result apart", () => {
    expect(lastReviewKind("awaiting")).toBe("awaiting");
    expect(lastReviewKind(null)).toBe("none");
    expect(lastReviewKind("complete")).toBe("result");
  });
  it("pauses only open pull requests that were reviewed", () => {
    expect(canPause({ state: "open", last_review_status: "complete" })).toBe(true);
    expect(canPause({ state: "open", last_review_status: "awaiting" })).toBe(false);
    expect(canPause({ state: "merged", last_review_status: "complete" })).toBe(false);
  });
});

describe("branchLabel and neighbour", () => {
  it("formats the branch pair", () => {
    expect(branchLabel("main", "feat/x")).toBe("main ← feat/x");
    expect(branchLabel(null, "feat/x")).toBe("feat/x");
    expect(branchLabel(null, null)).toBe("—");
  });
  it("finds the next and previous row", () => {
    const ids = ["a", "b", "c"];
    expect(neighbour(ids, "b", 1)).toBe("c");
    expect(neighbour(ids, "b", -1)).toBe("a");
    expect(neighbour(ids, "a", -1)).toBeNull();
    expect(neighbour(ids, "x", 1)).toBeNull();
  });
});
