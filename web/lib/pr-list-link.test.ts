import { describe, expect, it } from "vitest";

import { listLinkStep, pullRequestListFilters, pullRequestListHref } from "./pr-list-link";

describe("pullRequestListHref", () => {
  it("narrows the list to the pull request's repository and its exact number", () => {
    const href = pullRequestListHref({ repo: "acme/shop", number: 42 });
    const url = new URL(href, "http://x");
    expect(url.pathname).toBe("/pull-requests");
    expect(url.searchParams.get("repo")).toBe("acme/shop");
    expect(url.searchParams.get("number")).toBe("42");
    // Not the search text: "#42" also finds titles and authors with 42 in them.
    expect(url.searchParams.get("q")).toBeNull();
  });

  it("is not the bare list", () => {
    expect(pullRequestListHref({ repo: "a", number: 1 })).not.toBe("/pull-requests");
  });

  it("survives names that need escaping", () => {
    const href = pullRequestListHref({ repo: "group/sub group&x", number: 7 });
    expect(pullRequestListFilters(new URL(href, "http://x").searchParams))
      .toEqual({ repo: "group/sub group&x", q: "#7", number: 7 });
  });
});

describe("pullRequestListFilters", () => {
  it("reads no filter from an empty or missing query", () => {
    expect(pullRequestListFilters(new URLSearchParams(""))).toEqual({ q: "", repo: "", number: null });
    expect(pullRequestListFilters(null)).toEqual({ q: "", repo: "", number: null });
  });

  it("shows the number in the search field the way the row names it", () => {
    expect(pullRequestListFilters(new URLSearchParams("number=42")).q).toBe("#42");
  });

  it("still reads plain search text", () => {
    expect(pullRequestListFilters(new URLSearchParams("q=cache")))
      .toEqual({ q: "cache", repo: "", number: null });
  });

  it("reads no number from one that is not a whole number above zero", () => {
    for (const raw of ["0", "-1", "4.2", "x", "042", "", "99999999999999999999"]) {
      expect(pullRequestListFilters(new URLSearchParams({ number: raw })).number, raw).toBeNull();
    }
  });
});

describe("listLinkStep", () => {
  const link = "repo=acme%2Fshop&number=42";

  it("does nothing while the query string stays the same", () => {
    expect(listLinkStep({ seen: link, leaving: false }, link)).toBeNull();
    // The page is taking the link off, and the URL has not changed yet.
    expect(listLinkStep({ seen: link, leaving: true }, link)).toBeNull();
  });

  it("applies a link followed while the page is open", () => {
    expect(listLinkStep({ seen: "", leaving: false }, link))
      .toEqual({ next: { seen: link, leaving: false }, apply: true });
  });

  it("keeps the reader's filters when the page took the link off itself", () => {
    expect(listLinkStep({ seen: link, leaving: true }, ""))
      .toEqual({ next: { seen: "", leaving: false }, apply: false });
  });

  it("applies the same link again once the page has taken it off", () => {
    // Open #42, change a filter (the link comes off), pick #42 again.
    let state = { seen: link, leaving: true };
    const off = listLinkStep(state, "");
    state = off!.next;
    expect(listLinkStep(state, link)).toEqual({ next: { seen: link, leaving: false }, apply: true });
  });

  it("clears the filters when the bare list is opened from a link (the sidebar)", () => {
    expect(listLinkStep({ seen: link, leaving: false }, ""))
      .toEqual({ next: { seen: "", leaving: false }, apply: true });
  });
});
