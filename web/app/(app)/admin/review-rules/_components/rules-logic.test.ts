import { describe, expect, it } from "vitest";

import {
  initialSearch,
  isoDay,
  matchesQuery,
  paginate,
  reduceSearch,
  SWITCH_STATES,
  toStateFilter,
  type SearchAction,
} from "./rules-logic";

const run = (actions: SearchAction[], from = initialSearch("")) =>
  actions.reduce(reduceSearch, from);

describe("search box and URL", () => {
  it("keeps what is typed while the URL has not caught up", () => {
    const s = run([
      { type: "type", text: "a" },
      { type: "type", text: "ab" },
      { type: "url", url: "" },
    ]);
    expect(s.text).toBe("ab");
    expect(s.pending).toBe(true);
  });

  it("does not let the late echo of an older value overwrite newer typing", () => {
    // "a" is written, the person types "b", "ab" is written; then the URL
    // reports "a" (the older echo) and later "ab".
    let s = run([
      { type: "type", text: "a" },
      { type: "committed", text: "a" },
      { type: "type", text: "ab" },
      { type: "committed", text: "ab" },
    ]);
    s = reduceSearch(s, { type: "url", url: "a" });
    expect(s.text).toBe("ab");
    s = reduceSearch(s, { type: "url", url: "ab" });
    expect(s.text).toBe("ab");
    expect(s.awaiting).toEqual([]);
  });

  it("skips an echo the router never reported", () => {
    let s = run([
      { type: "type", text: "a" },
      { type: "committed", text: "a" },
      { type: "type", text: "ab" },
      { type: "committed", text: "ab" },
    ]);
    s = reduceSearch(s, { type: "url", url: "ab" });
    expect(s.text).toBe("ab");
    expect(s.awaiting).toEqual([]);
  });

  it("follows a change from outside when nothing is pending", () => {
    let s = run([
      { type: "type", text: "billing" },
      { type: "committed", text: "billing" },
      { type: "url", url: "billing" },
    ]);
    s = reduceSearch(s, { type: "url", url: "" });
    expect(s.text).toBe("");
    expect(s.pending).toBe(false);
  });

  it("expects no echo when the written value is the URL's own", () => {
    const s = run([
      { type: "type", text: "a" },
      { type: "type", text: "" },
      { type: "committed", text: "" },
    ]);
    expect(s.awaiting).toEqual([]);
    expect(reduceSearch(s, { type: "url", url: "x" }).text).toBe("x");
  });

  it("starts from the URL (a pasted link)", () => {
    expect(initialSearch("retry").text).toBe("retry");
  });

  it("ignores a repeat of the same URL value", () => {
    const s = initialSearch("x");
    expect(reduceSearch(s, { type: "url", url: "x" })).toBe(s);
  });
});

describe("state filter and query", () => {
  it("falls back to active for anything unknown", () => {
    expect(toStateFilter("pending")).toBe("pending");
    expect(toStateFilter("all")).toBe("all");
    expect(toStateFilter("nope")).toBe("active");
    expect(toStateFilter("")).toBe("active");
    // "disabled" is a state of blocking checks only.
    expect(toStateFilter("disabled")).toBe("active");
    expect(toStateFilter("disabled", SWITCH_STATES)).toBe("disabled");
    expect(toStateFilter("pending", SWITCH_STATES)).toBe("active");
  });

  it("matches every word, in any order, ignoring case", () => {
    expect(matchesQuery("No raw SQL in handlers", "sql HANDLERS")).toBe(true);
    expect(matchesQuery("No raw SQL in handlers", "sql retry")).toBe(false);
    expect(matchesQuery("anything", "   ")).toBe(true);
  });
});

describe("paging", () => {
  const rows = Array.from({ length: 120 }, (_, i) => i);

  it("gives the first page and its range", () => {
    const p = paginate(rows, 0, 50);
    expect(p.rows).toHaveLength(50);
    expect([p.from, p.to, p.total, p.pages]).toEqual([1, 50, 120, 3]);
  });

  it("clamps a page past the end", () => {
    const p = paginate(rows, 9, 50);
    expect(p.page).toBe(2);
    expect([p.from, p.to]).toEqual([101, 120]);
  });

  it("handles an empty list", () => {
    const p = paginate([], 0);
    expect([p.from, p.to, p.pages]).toEqual([0, 0, 1]);
  });
});

describe("dates", () => {
  it("keeps the day only", () => {
    expect(isoDay("2027-01-01T00:00:00Z")).toBe("2027-01-01");
    expect(isoDay(null)).toBe("");
  });
});
