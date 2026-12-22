import { describe, expect, it } from "vitest";

import {
  columnsForWidth,
  failureText,
  initialSearch,
  isoDay,
  matchesQuery,
  neighbourOf,
  openAfterDecision,
  paginate,
  reduceSearch,
  staysInFilter,
  stripKeyTarget,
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

describe("the open panel after a decision", () => {
  it("knows when an approved row leaves the list", () => {
    expect(staysInFilter("pending", "active")).toBe(false);
    expect(staysInFilter("all", "active")).toBe(true);
    expect(staysInFilter("active", "active")).toBe(true);
    expect(staysInFilter("pending", "rejected")).toBe(false);
  });

  it("opens the next row, else the previous, else none", () => {
    expect(neighbourOf(["1", "2", "3"], "2")).toBe("3");
    expect(neighbourOf(["1", "2", "3"], "3")).toBe("2");
    expect(neighbourOf(["1"], "1")).toBeNull();
    expect(neighbourOf(["1", "2"], "9")).toBeNull();
  });

  it("judges the move on the page as it is when the request comes back", () => {
    const ids = ["1", "2", "3"];
    const now = { openId: "2", filter: "pending" as const, ids };
    expect(openAfterDecision(now, "2", "active", ids)).toEqual({ open: "3" });
    // The last row: the panel closes.
    expect(openAfterDecision({ ...now, openId: "1", ids: ["1"] }, "1", "active", ["1"])).toEqual({ open: undefined });
    // Closed, or moved to another row, while the request ran: left alone.
    expect(openAfterDecision({ ...now, openId: null }, "2", "active", ids)).toBeNull();
    expect(openAfterDecision({ ...now, openId: "3" }, "2", "active", ids)).toBeNull();
    // The row stays in the list: nothing to move.
    expect(openAfterDecision({ ...now, filter: "all" }, "2", "active", ids)).toBeNull();
    // A search typed meanwhile: the neighbour comes from the list shown now.
    expect(openAfterDecision({ ...now, ids: ["2", "7"] }, "2", "active", ids)).toEqual({ open: "7" });
    // The list shown now no longer has the row: the one of the click decides.
    expect(openAfterDecision({ ...now, ids: ["7"] }, "2", "rejected", ids)).toEqual({ open: "3" });
  });
});

describe("the kind strip and the keyboard", () => {
  it("moves with the arrows and wraps around", () => {
    expect(stripKeyTarget("ArrowRight", 0, 4)).toBe(1);
    expect(stripKeyTarget("ArrowRight", 3, 4)).toBe(0);
    expect(stripKeyTarget("ArrowLeft", 0, 4)).toBe(3);
    expect(stripKeyTarget("Home", 2, 4)).toBe(0);
    expect(stripKeyTarget("End", 0, 4)).toBe(3);
  });

  it("leaves other keys and an empty strip alone", () => {
    expect(stripKeyTarget("Enter", 0, 4)).toBeNull();
    expect(stripKeyTarget("ArrowRight", 0, 0)).toBeNull();
  });
});

describe("a refused write", () => {
  it("says the refusal in words instead of the API's text", () => {
    const refused = Object.assign(new Error("Admin scope required"), { status: 403 });
    expect(failureText(refused, "Only global administrators can.")).toBe("Only global administrators can.");
  });

  it("keeps any other failure's message", () => {
    const broken = Object.assign(new Error("Name is taken"), { status: 409 });
    expect(failureText(broken, "x")).toBe("Name is taken");
    expect(failureText("offline", "x")).toBe("offline");
  });
});

describe("columns on a narrow table", () => {
  const cols = [{ id: "title" }, { id: "applies" }, { id: "severity" }, { id: "source" }, { id: "state" }];

  it("leaves out the wide-only columns below 1280px and keeps the order", () => {
    expect(columnsForWidth(cols, false, ["severity", "source"]).map((c) => c.id))
      .toEqual(["title", "applies", "state"]);
  });

  it("keeps every column on a wide screen", () => {
    expect(columnsForWidth(cols, true, ["severity"])).toHaveLength(5);
  });
});
