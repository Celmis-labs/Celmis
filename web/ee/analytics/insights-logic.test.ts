// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

import { describe, expect, it } from "vitest";

import {
  anyNumber, anyPositive, availableViews, hasAny, parsePeriod, peakIndex, peakOf, periodSupported, resolvePeriod, subtitleKey, totalOf, viewHref,
} from "@/ee/analytics/insights-logic";

describe("parsePeriod", () => {
  it("accepts the five values and nothing else", () => {
    expect(["7", "15", "30", "90", "180"].map(parsePeriod)).toEqual([7, 15, 30, 90, 180]);
    expect(parsePeriod("45")).toBeNull();
    expect(parsePeriod("30d")).toBeNull();
    expect(parsePeriod("")).toBeNull();
    expect(parsePeriod(null)).toBeNull();
    expect(parsePeriod("-30")).toBeNull();
  });
});

describe("resolvePeriod", () => {
  it("keeps a period the view's API takes", () => {
    expect(resolvePeriod("7", "reviews")).toBe(7);
    expect(resolvePeriod("180", "delivery")).toBe(180);
  });
  it("falls back to 30 days for one it does not take, or none", () => {
    expect(resolvePeriod("180", "reviews")).toBe(30);
    expect(resolvePeriod("7", "delivery")).toBe(30);
    expect(resolvePeriod("15", "reviews")).toBe(30);
    expect(resolvePeriod(undefined, "reviews")).toBe(30);
    expect(resolvePeriod("junk", "delivery")).toBe(30);
  });
});

describe("periodSupported", () => {
  it("is the union split by what each API allows", () => {
    expect([7, 15, 30, 90, 180].filter((p) => periodSupported("reviews", p))).toEqual([7, 30, 90]);
    expect([7, 15, 30, 90, 180].filter((p) => periodSupported("delivery", p))).toEqual([15, 30, 90, 180]);
  });
});

describe("viewHref", () => {
  it("keeps the old routes and carries a period the other view can show", () => {
    expect(viewHref("delivery", 90)).toBe("/productivity?days=90");
    expect(viewHref("reviews", 7)).toBe("/analytics?days=7");
  });
  it("leaves the period out when it is the default or not supported there", () => {
    expect(viewHref("delivery", 30)).toBe("/productivity");
    expect(viewHref("delivery", 7)).toBe("/productivity");
    expect(viewHref("reviews", 180)).toBe("/analytics");
  });
});

describe("availableViews", () => {
  it("always offers the current view", () => {
    expect(availableViews({ current: "reviews", canReviews: false, canDelivery: false })).toEqual(["reviews"]);
    expect(availableViews({ current: "delivery", canReviews: undefined, canDelivery: undefined })).toEqual(["delivery"]);
  });
  it("adds the other only for someone who may open it", () => {
    expect(availableViews({ current: "reviews", canReviews: true, canDelivery: true })).toEqual(["reviews", "delivery"]);
    expect(availableViews({ current: "delivery", canReviews: true, canDelivery: true })).toEqual(["reviews", "delivery"]);
    expect(availableViews({ current: "reviews", canReviews: true, canDelivery: false })).toEqual(["reviews"]);
    expect(availableViews({ current: "delivery", canReviews: undefined, canDelivery: true })).toEqual(["delivery"]);
  });
});

describe("series helpers", () => {
  it("count, peak and find the peak", () => {
    expect(totalOf([1, 0, 4])).toBe(5);
    expect(peakOf([1, 0, 4, 2])).toBe(4);
    expect(peakIndex([1, 0, 4, 4])).toBe(2);
    expect(peakIndex([0, 0])).toBe(-1);
    expect(peakOf([])).toBe(0);
  });
  it("say whether anything happened", () => {
    expect(hasAny([0, 0, 0])).toBe(false);
    expect(hasAny([0, 2])).toBe(true);
    expect(hasAny([])).toBe(false);
  });
});

describe("row helpers", () => {
  const rows = [{ a: 0, b: null }, { a: 0, b: 0 }];
  it("anyPositive ignores zeros and nulls", () => {
    expect(anyPositive(rows, ["a", "b"])).toBe(false);
    expect(anyPositive([...rows, { a: 2, b: null }], ["a"])).toBe(true);
    expect(anyPositive([], ["a"])).toBe(false);
  });
  it("anyNumber counts a zero but not a null", () => {
    expect(anyNumber(rows, ["a"])).toBe(true);
    expect(anyNumber([{ b: null }], ["b"])).toBe(false);
    expect(anyNumber([{ b: "x" }], ["b"])).toBe(false);
  });
});

describe("subtitleKey", () => {
  it("names the cost only to whoever is shown the cost tile", () => {
    expect(subtitleKey("reviews", true)).toBe("analytics.insights.subtitleReviews");
    expect(subtitleKey("reviews", false)).toBe("analytics.insights.subtitleReviewsNoCost");
  });
  it("says the same of Delivery to everyone", () => {
    expect(subtitleKey("delivery", true)).toBe("analytics.insights.subtitleDelivery");
    expect(subtitleKey("delivery", false)).toBe("analytics.insights.subtitleDelivery");
  });
});
