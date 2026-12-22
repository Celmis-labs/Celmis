import { describe, expect, it } from "vitest";

import type { Budget, SpendGroupRow } from "@/lib/api";

import {
  DEFAULT_VIEW, NULL_KEY, activeFilterKeys, budgetChip, bucketForPreset, callsBlocked,
  draftBody, draftFrom, focusAfterRemove, formatters, isEmptyWindow, parseView, queryFor, removeFilter,
  serializeView, seriesHasData, shareBasis, shareOf, toggleFilter, validateDraft, windowFor,
  withRange, type UsageView,
} from "./usage-logic";

const budget = (over: Partial<Budget> = {}): Budget => ({
  workspace_id: "w", cap_usd: 50, spent_usd: 12.345, used_pct: 25, hard_stop: false,
  alert_pct: 80, enabled: true, over_cap: false, over_alert: false, ...over,
});

const row = (over: Partial<SpendGroupRow> = {}): SpendGroupRow => ({
  key: "k", calls: 1, tokens_in: 0, tokens_out: 0, cached_tokens_in: 0, cost_usd: 0, ...over,
});

describe("the view in the URL", () => {
  it("an empty query is the default view, and the default view is an empty query", () => {
    expect(parseView("")).toEqual(DEFAULT_VIEW);
    expect(serializeView(DEFAULT_VIEW)).toBe("");
  });

  it("the breakdown and the row-click filters survive a round trip (a reload)", () => {
    const view: UsageView = {
      ...DEFAULT_VIEW,
      by: "model",
      metric: "tokens",
      bucket: "week",
      all: true,
      filters: { surface: "review", repo: "acme/api" },
    };
    const search = serializeView(view);
    expect(search).toContain("by=model");
    expect(search).toContain("surface=review");
    expect(parseView(search)).toEqual(view);
    expect(parseView(`?${search}`)).toEqual(view);
  });

  it("keeps the custom dates only with the custom period", () => {
    const custom = { ...DEFAULT_VIEW, range: "custom" as const, since: "2026-08-01", until: "2026-08-03" };
    expect(parseView(serializeView(custom))).toEqual(custom);
    expect(serializeView({ ...custom, range: "d7" })).toBe("range=d7");
    expect(parseView("range=d7&since=2026-08-01").since).toBe("");
  });

  it("falls back to the default for values a later build does not know", () => {
    const v = parseView("by=team&bucket=minute&metric=joy&range=forever&since=yesterday");
    expect(v.by).toBe("surface");
    expect(v.bucket).toBe("day");
    expect(v.metric).toBe("cost");
    expect(v.range).toBe("d30");
  });

  it("ignores a filter on the NULL row and parameters it does not own", () => {
    expect(parseView(`repo=${encodeURIComponent(NULL_KEY)}`).filters).toEqual({});
    expect(serializeView({ ...DEFAULT_VIEW, by: "user" }, "tour=1&by=model")).toBe("tour=1&by=user");
  });
});

describe("the window", () => {
  const now = new Date(2026, 11, 21, 15, 30);

  it("today and this month send a calendar start, the day counts do not", () => {
    expect(windowFor("today", "", "", now)).toEqual({ days: 1, since: new Date(2026, 11, 21).toISOString() });
    expect(windowFor("month", "", "", now)).toEqual({ days: 31, since: new Date(2026, 11, 1).toISOString() });
    expect(windowFor("d7", "", "", now)).toEqual({ days: 7 });
    expect(windowFor("d90", "", "", now)).toEqual({ days: 90 });
    expect(windowFor("d30", "", "", now)).toEqual({ days: 30 });
  });

  it("a custom period is whole local days", () => {
    const q = windowFor("custom", "2026-08-01", "2026-08-03", now);
    expect(q.since).toBe(new Date(2026, 7, 1, 0, 0, 0).toISOString());
    expect(q.until).toBe(new Date(2026, 7, 3, 23, 59, 59).toISOString());
    expect(windowFor("custom", "", "", now)).toEqual({ days: 30 });
  });

  it("today reads in hours, and hours go back to days when leaving it", () => {
    expect(bucketForPreset("today", "week")).toBe("hour");
    expect(bucketForPreset("d7", "hour")).toBe("day");
    expect(bucketForPreset("d90", "week")).toBe("week");
    expect(withRange(DEFAULT_VIEW, "today")).toMatchObject({ range: "today", bucket: "hour" });
  });

  it("one query carries the window, the filters and the row limit", () => {
    const q = queryFor({ ...DEFAULT_VIEW, all: true, filters: { agent: "security" } }, now);
    expect(q).toEqual({ days: 30, agent: "security", limit: 500 });
    expect(queryFor(DEFAULT_VIEW, now)).toEqual({ days: 30 });
  });
});

describe("filters", () => {
  it("a click pins a value and a second click on it takes it off", () => {
    const on = toggleFilter({}, "surface", "review");
    expect(on).toEqual({ surface: "review" });
    expect(toggleFilter(on, "surface", "qa")).toEqual({ surface: "qa" });
    expect(toggleFilter(on, "surface", "review")).toEqual({});
  });

  it("the NULL row is not a value to filter by", () => {
    expect(toggleFilter({}, "repo", NULL_KEY)).toEqual({});
  });

  it("removing a chip moves focus to the next chip, else the previous one", () => {
    const keys = ["surface", "repo", "agent"] as const;
    expect(focusAfterRemove(keys, "surface")).toBe("repo");
    expect(focusAfterRemove(keys, "agent")).toBe("repo");
    expect(focusAfterRemove(keys, "repo")).toBe("agent");
    expect(focusAfterRemove(["model"], "model")).toBeNull();
    expect(focusAfterRemove(["model"], "repo")).toBeNull();
  });

  it("chips come in a fixed order and each can be removed", () => {
    const f = { agent: "a", surface: "s", repo: "r" };
    expect(activeFilterKeys(f)).toEqual(["surface", "repo", "agent"]);
    expect(removeFilter(f, "repo")).toEqual({ agent: "a", surface: "s" });
  });
});

describe("numbers", () => {
  it("an empty window is one with no calls, not one that has not loaded", () => {
    expect(isEmptyWindow(undefined)).toBe(false);
    expect(isEmptyWindow({ calls: 0 })).toBe(true);
    expect(isEmptyWindow({ calls: 3 })).toBe(false);
  });

  it("a series with only zero bars has nothing to draw", () => {
    const p = { date: "2026-12-01", cost_usd: 0, tokens_in: 10, tokens_out: 0, calls: 1 };
    expect(seriesHasData([p], "cost")).toBe(false);
    expect(seriesHasData([p], "tokens")).toBe(true);
    expect(seriesHasData([], "calls")).toBe(false);
  });

  it("the share falls back from cost to tokens to calls", () => {
    expect(shareBasis({ cost_usd: 1, tokens_in: 0, tokens_out: 0 })).toBe("cost");
    expect(shareBasis({ cost_usd: 0, tokens_in: 5, tokens_out: 5 })).toBe("tokens");
    expect(shareBasis({ cost_usd: 0, tokens_in: 0, tokens_out: 0 })).toBe("calls");
    const s = { cost_usd: 0, tokens_in: 60, tokens_out: 40, calls: 4 };
    expect(shareOf(row({ tokens_in: 20, tokens_out: 5 }), s)).toBe(25);
    expect(shareOf(row(), { cost_usd: 0, tokens_in: 0, tokens_out: 0, calls: 0 })).toBe(0);
  });

  it("formats in the app's locale: money with cents, small costs with four places", () => {
    const en = formatters("en");
    expect(en.money(61.2)).toBe("$61.20");
    expect(en.money(50)).toBe("$50.00");
    expect(en.usd(0.0001)).toBe("$0.0001");
    expect(en.usd(12.345)).toBe("$12.35");
    // One precision per column: cents unless a value would read $0.00.
    const col = en.usdColumn([1.08, 0.6]);
    expect([col(1.08), col(0.6)]).toEqual(["$1.08", "$0.60"]);
    const fine = en.usdColumn([1.08, 0.0001, 0]);
    expect([fine(1.08), fine(0.0001), fine(0)]).toEqual(["$1.0800", "$0.0001", "$0.0000"]);
    expect(en.usd(0)).toBe("$0.00");
    expect(en.int(1234.4)).toBe("1,234");
    expect(en.share(4.25)).toBe("4.3%");
    expect(en.share(42.4)).toBe("42%");
    const de = formatters("de");
    expect(de.int(1234)).toBe("1.234");
    expect(de.money(61.2)).toMatch(/^61,20\s\$$/);
  });

  it("a plain-date bucket stays on its own day, in the locale's words", () => {
    const en = formatters("en");
    expect(en.bucket("2026-12-01", "day")).toBe("Dec 01");
    expect(en.bucket("2026-12-01", "month")).toBe("Dec 2026");
    expect(formatters("uk").bucket("2026-12-01", "month")).toMatch(/2026/);
    expect(en.dateTime(null)).toBe("—");
    expect(en.dateTime("not a date")).toBe("not a date");
  });
});

describe("the budget", () => {
  it("no cap reads as no budget, a cap as a meter in cents", () => {
    expect(budgetChip(undefined)).toEqual({ kind: "none" });
    expect(budgetChip(budget({ enabled: false, cap_usd: 0 }))).toEqual({ kind: "none" });
    expect(budgetChip(budget())).toEqual({ kind: "meter", spent: 12.35, cap: 50, threshold: 0.8 });
    expect(budgetChip(budget({ alert_pct: 0 }))).toMatchObject({ threshold: 0.8 });
  });

  it("calls are blocked only past the cap with the hard stop on", () => {
    expect(callsBlocked(budget({ over_cap: true, hard_stop: true }))).toBe(true);
    expect(callsBlocked(budget({ over_cap: true, hard_stop: false }))).toBe(false);
    expect(callsBlocked(budget({ over_cap: false, hard_stop: true }))).toBe(false);
    expect(callsBlocked(undefined)).toBe(false);
  });

  it("the draft starts from the saved budget and keeps all three fields", () => {
    expect(draftFrom(undefined)).toEqual({ cap: "0", alertPct: "80", hardStop: false });
    const d = draftFrom(budget({ hard_stop: true, alert_pct: 90 }));
    expect(d).toEqual({ cap: "50", alertPct: "90", hardStop: true });
    expect(draftBody(d)).toEqual({ monthly_usd_cap: 50, alert_pct: 90, hard_stop: true });
  });

  it("refuses a negative or empty cap and an alert outside 1–100", () => {
    expect(validateDraft({ cap: "0", alertPct: "80", hardStop: false })).toEqual({});
    expect(validateDraft({ cap: "-1", alertPct: "80", hardStop: false })).toEqual({ cap: "invalid" });
    expect(validateDraft({ cap: "", alertPct: "0", hardStop: false })).toEqual({ cap: "invalid", alertPct: "invalid" });
    expect(validateDraft({ cap: "10", alertPct: "101", hardStop: false })).toEqual({ alertPct: "invalid" });
  });
});
