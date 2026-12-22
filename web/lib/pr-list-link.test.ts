import { describe, expect, it } from "vitest";

import { pullRequestListFilters, pullRequestListHref } from "./pr-list-link";

describe("pullRequestListHref", () => {
  it("narrows the list to the pull request's repository and number", () => {
    const href = pullRequestListHref({ repo: "acme/shop", number: 42 });
    const url = new URL(href, "http://x");
    expect(url.pathname).toBe("/pull-requests");
    expect(url.searchParams.get("repo")).toBe("acme/shop");
    expect(url.searchParams.get("q")).toBe("#42");
  });

  it("is not the bare list", () => {
    expect(pullRequestListHref({ repo: "a", number: 1 })).not.toBe("/pull-requests");
  });

  it("survives names that need escaping", () => {
    const href = pullRequestListHref({ repo: "group/sub group&x", number: 7 });
    expect(pullRequestListFilters(new URL(href, "http://x").searchParams))
      .toEqual({ repo: "group/sub group&x", q: "#7" });
  });
});

describe("pullRequestListFilters", () => {
  it("reads no filter from an empty or missing query", () => {
    expect(pullRequestListFilters(new URLSearchParams(""))).toEqual({ q: "", repo: "" });
    expect(pullRequestListFilters(null)).toEqual({ q: "", repo: "" });
  });
});
