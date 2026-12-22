import { describe, expect, it } from "vitest";

import { PR_FILTER_SCHEMA, toPrNumber } from "@/app/(app)/pull-requests/_components/pr-logic";
import { decodeFilters, encodeFilters, hrefWith, withParam } from "./url-filters";
import { pullRequestListHref } from "./pr-list-link";

const pr = { id: "pr-uuid-1", repo: "acme/shop", number: 42 };

describe("pullRequestListHref", () => {
  it("narrows the list to the pull request's repository and its exact number", () => {
    const url = new URL(pullRequestListHref(pr), "http://x");
    expect(url.pathname).toBe("/pull-requests");
    expect(url.searchParams.get("repo")).toBe("acme/shop");
    expect(url.searchParams.get("number")).toBe("42");
    // Not the search text: "#42" also finds titles and authors with 42 in them.
    expect(url.searchParams.get("q")).toBeNull();
  });

  it("opens that pull request's side panel", () => {
    const url = new URL(pullRequestListHref(pr), "http://x");
    expect(url.searchParams.get("open")).toBe("pr-uuid-1");
  });

  it("is not the bare list", () => {
    expect(pullRequestListHref({ id: "x", repo: "a", number: 1 })).not.toBe("/pull-requests");
  });

  it("is read by the page as exactly those filters, every other one off", () => {
    const href = pullRequestListHref({ id: "id&1", repo: "group/sub group&x", number: 7 });
    const search = new URL(href, "http://x").searchParams;
    const values = decodeFilters(search, PR_FILTER_SCHEMA);
    expect(values).toEqual({ q: "", repo: "group/sub group&x", state: "", last: "", bucket: "", number: "7" });
    expect(toPrNumber(values.number as string)).toBe(7);
    expect(search.get("open")).toBe("id&1");
  });

  it("narrows the list and opens the panel again when followed a second time", () => {
    // The page writes every filter change and the open row into the URL, so
    // once the reader has moved away from the link, the link is a new URL
    // again and replaces all of it.
    const link = new URL(pullRequestListHref(pr), "http://x");
    let query = link.searchParams.toString();
    query = encodeFilters(query, { number: undefined, state: "merged" }, PR_FILTER_SCHEMA);
    query = withParam(query, "open", null);
    const moved = hrefWith("/pull-requests", query);
    expect(moved).not.toBe(pullRequestListHref(pr));

    const again = new URL(pullRequestListHref(pr), "http://x").searchParams;
    expect(decodeFilters(again, PR_FILTER_SCHEMA))
      .toEqual({ q: "", repo: "acme/shop", state: "", last: "", bucket: "", number: "42" });
    expect(again.get("open")).toBe("pr-uuid-1");
  });
});
