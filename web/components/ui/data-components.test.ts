import { readFileSync } from "node:fs";
import path from "node:path";
import { createElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { Tag } from "@/components/ui/badge";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { DetailRail, DetailRailSection } from "@/components/ui/detail-rail";
import { FilterBar } from "@/components/ui/filter-bar";
import { KeyValueList } from "@/components/ui/key-value";
import { SearchField } from "@/components/ui/search-field";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { SidePanel } from "@/components/ui/side-panel";
import { StatTile, StatTileGrid } from "@/components/ui/stat-tile";

/** `createElement` with the children as arguments, as the other markup tests do. */
const h = createElement as (type: unknown, props: Record<string, unknown> | null, ...children: unknown[]) => ReactElement;
const html = (el: ReactElement) => renderToStaticMarkup(el);
const count = (s: string, re: RegExp) => (s.match(re) ?? []).length;

type Row = { id: string; name: string; repo: string; n: number; sha: string };
const rows: Row[] = [
  { id: "r1", name: "First run", repo: "acme/api", n: 3, sha: "9f2c41a" },
  { id: "r2", name: "Second run", repo: "acme/web", n: 12, sha: "b7d03e8" },
  { id: "r3", name: "Third run", repo: "acme/api", n: 0, sha: "1a5e9c2" },
];
const columns: DataTableColumn<Row>[] = [
  { id: "name", header: "Name", cell: (r) => r.name, link: true, priority: 1 },
  { id: "repo", header: "Repository", cell: (r) => r.repo, priority: 2 },
  { id: "n", header: "Findings", cell: (r) => r.n, numeric: true, sortable: true, priority: 3, cards: "hide" },
  { id: "sha", header: "Commit", cell: (r) => r.sha, mono: true, priority: 4 },
];
const base = { label: "Runs", columns, rows, rowId: (r: Row) => r.id, rowLabel: (r: Row) => r.name, layout: "table" as const };

describe("DataTable as a table", () => {
  it("is a real table with a column head per column and a row per row", () => {
    const out = html(h(DataTable, base));
    expect(out).toContain('<table');
    expect(out).toContain('aria-label="Runs"');
    expect(count(out, /<th /g)).toBe(4);
    expect(count(out, /data-row-index=/g)).toBe(3);
  });

  it("right-aligns numbers with tabular figures and sets identifiers in mono", () => {
    const out = html(h(DataTable, base));
    expect(out).toMatch(/<td class="[^"]*text-right[^"]*tabular-nums[^"]*">3</);
    expect(out).toMatch(/<td class="[^"]*font-mono[^"]*">9f2c41a</);
  });

  it("gives the first row the one stop in the Tab order", () => {
    const out = html(h(DataTable, base));
    expect(count(out, /<tr[^>]*data-row-index="\d"[^>]*tabindex="0"/g)).toBe(1);
    expect(out).toMatch(/data-row-index="0"[^>]*tabindex="0"/);
    expect(out).toMatch(/data-row-index="1"[^>]*tabindex="-1"/);
  });

  it("marks the sorted column in the head and names the sort button", () => {
    const out = html(h(DataTable, { ...base, sort: { column: "n", direction: "desc" }, onSortChange: () => undefined }));
    expect(out).toContain('aria-sort="descending"');
    expect(out).toContain('aria-label="Sort by Findings"');
    expect(out).not.toContain('aria-label="Sort by Name"');
  });

  it("makes the link column a real link and adds a quiet one when no column is the link", () => {
    const linked = html(h(DataTable, { ...base, rowHref: (r: Row) => `/runs/${r.id}` }));
    expect(linked).toContain('href="/runs/r1"');
    expect(count(linked, /data-row-link/g)).toBe(3);
    const noLinkColumn = html(h(DataTable, { ...base, columns: columns.map((c) => ({ ...c, link: false })), rowHref: (r: Row) => `/runs/${r.id}` }));
    expect(noLinkColumn).toMatch(/<a [^>]*tabindex="-1"[^>]*data-row-link|<a [^>]*data-row-link[^>]*tabindex="-1"/);
  });

  it("adds a row menu as the last cell with an accessible name per row", () => {
    const out = html(h(DataTable, { ...base, rowMenu: () => [{ id: "a", label: "Open", onSelect: () => undefined }] }));
    expect(out).toContain('aria-label="Actions for First run"');
    expect(count(out, /aria-haspopup="menu"/g)).toBe(3);
  });

  it("adds a checkbox column with a named box per row and a select-all in the head", () => {
    const out = html(h(DataTable, { ...base, selectable: true }));
    expect(out).toContain('aria-label="Select all rows"');
    expect(out).toContain('aria-label="Select Second run"');
  });

  it("turns the toolbar into a bulk bar while rows are selected", () => {
    const plain = html(h(DataTable, { ...base, selectable: true, toolbar: "TOOLS" }));
    expect(plain).toContain("TOOLS");
    expect(plain).not.toContain("selected");
    const bulk = html(h(DataTable, {
      ...base, selectable: true, toolbar: "TOOLS", initialSelectedIds: ["r1", "r3"],
      bulkActions: () => "BULK",
    }));
    expect(bulk).not.toContain("TOOLS");
    expect(bulk).toContain("2 selected");
    expect(bulk).toContain("BULK");
    expect(bulk).toContain(">Clear<");
    expect(count(bulk, /data-selected="true"/g)).toBe(2);
    expect(bulk).toContain("bg-[var(--color-selected)]");
  });

  it("draws a second line under a row", () => {
    const out = html(h(DataTable, { ...base, rowDetail: (r: Row) => (r.id === "r2" ? "Timed out" : null) }));
    expect(count(out, /Timed out/g)).toBe(1);
  });

  it("shows the row whose panel is open as current", () => {
    const out = html(h(DataTable, { ...base, openId: "r2" }));
    expect(out).toMatch(/aria-current="true"[^>]*>|data-row-index="1"[^>]*aria-current="true"/);
    expect(count(out, /aria-current="true"/g)).toBe(1);
  });

  it("groups rows under headings that say whether they are open", () => {
    const out = html(h(DataTable, { ...base, groupBy: (r: Row) => r.repo, defaultCollapsedGroups: ["acme/web"] }));
    expect(count(out, /aria-expanded="true"/g)).toBe(1);
    expect(count(out, /aria-expanded="false"/g)).toBe(1);
    expect(out).toContain("First run");
    expect(out).not.toContain("Second run");
  });

  it("shows a footer with the range and the two buttons, disabled where there is no page", () => {
    const out = html(h(DataTable, { ...base, pagination: { from: 1, to: 3, total: 48, hasPrevious: false, hasNext: true, onPrevious: () => undefined, onNext: () => undefined } }));
    expect(out).toContain("1–3 of 48");
    expect(out).toMatch(/<button[^>]*disabled=""[^>]*>Previous</);
    expect(out).not.toMatch(/<button[^>]*disabled=""[^>]*>Next</);
    const open = html(h(DataTable, { ...base, pagination: { from: 1, to: 3, hasPrevious: false, hasNext: false, onPrevious: () => undefined, onNext: () => undefined } }));
    expect(open).toContain("1–3<");
  });
});

describe("DataTable states", () => {
  it("shows eight skeleton rows once the delay has passed, and says so to assistive technology", () => {
    const out = html(h(DataTable, { ...base, rows: [], loading: true, loadingDelayMs: 0 }));
    expect(count(out, /<tr/g)).toBe(1 + 8);
    expect(out).toContain("Loading rows");
    expect(out).toContain('aria-busy="true"');
  });

  it("shows no skeleton before the delay (what a first render is)", () => {
    const out = html(h(DataTable, { ...base, rows: [], loading: true, loadingDelayMs: 1000 }));
    expect(count(out, /<tr/g)).toBe(1);
    expect(out).not.toContain("Loading rows");
  });

  it("keeps the rows on screen while they reload", () => {
    const out = html(h(DataTable, { ...base, loading: true, loadingDelayMs: 0 }));
    expect(out).toContain("First run");
    expect(out).not.toContain("Loading rows");
  });

  it("puts the empty, filtered-empty and error slots inside the frame", () => {
    const frame = (extra: Record<string, unknown>) => html(h(DataTable, { ...base, rows: [], ...extra }));
    expect(frame({ empty: "NONE YET", filteredEmpty: "NO MATCH" })).toContain("NONE YET");
    expect(frame({ empty: "NONE YET", filteredEmpty: "NO MATCH" })).not.toContain("NO MATCH");
    expect(frame({ empty: "NONE YET", filteredEmpty: "NO MATCH", filtered: true })).toContain("NO MATCH");
    expect(frame({ empty: "NONE YET", filtered: true })).toContain("NONE YET");
    const err = frame({ empty: "NONE YET", error: "BROKEN" });
    expect(err).toContain("BROKEN");
    expect(err).not.toContain("NONE YET");
    expect(err).toContain("<th ");
  });

  it("does not show a footer under an empty list", () => {
    const out = html(h(DataTable, { ...base, rows: [], empty: "x", pagination: { from: 0, to: 0, hasPrevious: false, hasNext: false, onPrevious: () => undefined, onNext: () => undefined } }));
    expect(out).not.toContain("Previous");
  });
});

describe("DataTable on a phone", () => {
  const cards = (extra: Record<string, unknown> = {}) => html(h(DataTable, { ...base, layout: "cards", ...extra }));

  it("is a list, not a table", () => {
    const out = cards();
    expect(out).not.toContain("<table");
    expect(count(out, /<li /g)).toBe(3);
  });

  it("shows the two highest-priority columns and the mono columns as a meta line", () => {
    const out = cards();
    expect(out).toContain("First run");
    expect(out).toContain("acme/api");
    expect(out).toMatch(/font-mono[^>]*>.*9f2c41a/);
    // the numeric column is hidden on a phone
    expect(out).not.toMatch(/>3</);
  });

  it("keeps the checkbox, the menu, the second line and the keyboard stop", () => {
    const out = cards({ selectable: true, rowMenu: () => [{ id: "a", label: "Open", onSelect: () => undefined }], rowDetail: () => "WHY" });
    expect(out).toContain('aria-label="Select First run"');
    expect(out).toContain('aria-label="Actions for First run"');
    expect(count(out, /WHY/g)).toBe(3);
    expect(count(out, /<li[^>]*tabindex="0"/g)).toBe(1);
  });

  it("takes a custom meta line", () => {
    expect(cards({ cardMeta: (r: Row) => `META ${r.id}` })).toContain("META r2");
  });
});

describe("Tag", () => {
  it("is a span in the neutral tint, with no palette colour", () => {
    const out = html(h(Tag, null, "Optional"));
    expect(out).toMatch(/^<span /);
    expect(out).toContain("bg-[var(--color-muted)]");
    expect(out).toContain("rounded-sm");
    expect(out).toContain(">Optional<");
  });
});

describe("StatTile", () => {
  it("is a plain block without onPress", () => {
    const out = html(h(StatTile, { label: "Open", value: "12", note: "estimate" }));
    expect(out).not.toContain("<button");
    expect(out).toContain("12");
    expect(out).toContain("estimate");
    expect(out).toContain("tabular-nums");
  });

  it("is a button with aria-pressed as a filter, and looks selected only when pressed", () => {
    const on = html(h(StatTile, { label: "Failed", value: "5", onPress: () => undefined, pressed: true }));
    const off = html(h(StatTile, { label: "Failed", value: "5", onPress: () => undefined, pressed: false }));
    expect(on).toContain('aria-pressed="true"');
    expect(off).toContain('aria-pressed="false"');
    expect(on).toContain("border-[var(--color-border-strong)]");
    expect(off).not.toContain("border-[var(--color-border-strong)]");
  });

  it("shows a dash while loading, and says it is loading", () => {
    const out = html(h(StatTile, { label: "Open", value: "12", loading: true }));
    expect(out).toContain("—");
    expect(out).toContain("Loading");
    expect(out).not.toContain(">12<");
  });

  it("says in words that a figure is out of date, and carries meaning in a word as well as a colour", () => {
    const stale = html(h(StatTile, { label: "Cost", value: "$1", stale: true }));
    expect(stale).toContain("Out of date");
    const withStatus = html(h(StatTile, { label: "Failed", value: "5", tone: "danger", status: { icon: () => h("svg", { "data-icon": true }), word: "Up from last week" } }));
    expect(withStatus).toContain("Up from last week");
    // the numeral keeps its own ink whatever the tone
    expect(withStatus).toMatch(/font-mono[^"]*text-\[var\(--color-foreground\)\]/);
  });

  it("draws at most four tiles in a grid", () => {
    const tiles = [1, 2, 3, 4, 5].map((n) => h(StatTile, { key: n, label: `L${n}`, value: String(n) }));
    const out = html(h(StatTileGrid, null, ...tiles));
    expect(count(out, /tabular-nums/g)).toBe(4);
    expect(out).not.toContain("L5");
    expect(out).toContain("lg:grid-cols-4");
    expect(html(h(StatTileGrid, null, tiles[0], tiles[1]))).toContain("lg:grid-cols-2");
  });
});

describe("KeyValueList", () => {
  const items = [
    { key: "Repository", value: "acme/api" },
    { key: "Commit", value: "9f2c41a", mono: true, copy: true as const },
    { key: "Run", value: h("a", { href: "/r" }, "run 1"), mono: true, copy: "run_01" },
  ];

  it("is a description list of keys and values", () => {
    const out = html(h(KeyValueList, { items }));
    expect(out).toContain("<dl");
    expect(count(out, /<dt/g)).toBe(3);
    expect(count(out, /<dd/g)).toBe(3);
  });

  it("sets no margin of its own, so the gap its parent spaces sections with stays", () => {
    const dl = html(h(KeyValueList, { items })).match(/<dl class="([^"]*)"/)?.[1] ?? "";
    expect(dl).toContain("space-y-2");
    expect(dl).not.toMatch(/(^|\s)-?m[trblxyse]?-/);
  });

  it("gives copy buttons to the identifiers that ask for it, named by their key", () => {
    const out = html(h(KeyValueList, { items }));
    expect(out).toContain('aria-label="Copy Commit"');
    expect(out).toContain('aria-label="Copy Run"');
    expect(out).not.toContain('aria-label="Copy Repository"');
  });

  it("does not offer to copy a value it has no text for", () => {
    const out = html(h(KeyValueList, { items: [{ key: "Status", value: h("b", null, "x"), copy: true }] }));
    expect(out).not.toContain("<button");
  });

  it("says Copied where asked to start in that state", () => {
    const out = html(h(KeyValueList, { items, initialCopied: "Commit" }));
    expect(out).toContain("Copied");
    expect(count(out, /Copied/g)).toBe(1);
  });
});

describe("DetailRail", () => {
  const rail = (props: Record<string, unknown> = {}) =>
    html(h(DetailRail, props, h(DetailRailSection, { title: "About" }, "BODY")));

  it("is a named region with its sections headed", () => {
    const out = rail();
    expect(out).toContain('aria-label="Details"');
    expect(out).toMatch(/<h3[^>]*>About</);
    expect(out).toContain("BODY");
  });

  it("folds under a Details button below 1024px, closed unless asked", () => {
    expect(rail()).toContain('aria-expanded="false"');
    expect(rail({ defaultOpen: true })).toContain('aria-expanded="true"');
    expect(rail()).toContain("lg:hidden");
  });
});

describe("SegmentedControl", () => {
  const segs = [
    { value: "a", label: "Open", count: 12 },
    { value: "b", label: "Fixed", count: 0 },
  ];
  const seg = (props: Record<string, unknown> = {}) =>
    html(h(SegmentedControl, { label: "Show", value: "a", onValueChange: () => undefined, segments: segs, ...props }));

  it("keeps the tinted counts of the existing look by default", () => {
    expect(seg()).toContain("bg-[var(--color-primary-soft)]");
  });

  it("shows neutral mono counts, never the accent, in the neutral tone", () => {
    const out = seg({ tone: "neutral" });
    expect(out).not.toContain("primary");
    expect(out).toMatch(/font-mono[^"]*">12</);
    expect(out).toContain(">0<");
  });

  it("scrolls sideways instead of spilling out of its box", () => {
    expect(seg()).toContain("overflow-x-auto");
  });
});

describe("SearchField", () => {
  it("is a search landmark with a named input and the / hint", () => {
    const out = html(h(SearchField, { value: "", onChange: () => undefined }));
    expect(out).toContain('role="search"');
    expect(out).toContain('aria-label="Search"');
    expect(out).toContain('aria-keyshortcuts="/"');
    expect(out).toContain("<kbd");
    expect(out).not.toContain("Clear search");
  });

  it("swaps the hint for a named clear button once there is text", () => {
    const out = html(h(SearchField, { value: "bill", onChange: () => undefined }));
    expect(out).toContain('aria-label="Clear search"');
    expect(out).not.toContain("<kbd");
  });

  it("shows no hint when the shortcut is off", () => {
    const out = html(h(SearchField, { value: "", onChange: () => undefined, shortcut: false }));
    expect(out).not.toContain("<kbd");
    expect(out).not.toContain("aria-keyshortcuts");
  });
});

describe("FilterBar", () => {
  const opt = [{ value: "x", label: "Ex" }];
  const mk = (n: number, set: Record<number, string> = {}) =>
    Array.from({ length: n }, (_, i) => ({ id: `f${i}`, label: `Filter${i}`, value: set[i] ?? "", options: opt, onChange: () => undefined }));
  const bar = (filters: ReturnType<typeof mk>, extra: Record<string, unknown> = {}) =>
    html(h(FilterBar, { search: { value: "", onChange: () => undefined }, filters, ...extra }));

  it("starts with the search field, then the selects", () => {
    const out = bar(mk(2));
    expect(out.indexOf('role="search"')).toBeGreaterThan(-1);
    expect(out.indexOf('role="search"')).toBeLessThan(out.indexOf("All Filter0"));
  });

  it("shows four filters and folds the rest under More filters", () => {
    const out = bar(mk(6));
    expect(out).toContain("All Filter3");
    expect(out).not.toContain("All Filter4");
    expect(out).toContain(">More filters<");
    expect(bar(mk(4))).not.toContain("More filters");
  });

  it("counts the active folded filters on the More filters button, and lists the folded ones when open", () => {
    expect(bar(mk(6, { 5: "x" }))).toContain("More filters (1)");
    expect(bar(mk(6), { defaultMoreOpen: true })).toContain("All Filter5");
  });

  it("shows a removable chip per active filter, with a named remove button", () => {
    const out = bar(mk(3, { 0: "x", 2: "x" }));
    expect(out).toContain("Filter0: Ex");
    expect(out).toContain('aria-label="Remove filter Filter2: Ex"');
    expect(out).toContain(">Clear all<");
    expect(bar(mk(3, { 1: "x" }))).not.toContain("Clear all");
    expect(bar(mk(3))).not.toContain("Active filters");
  });

  it("puts the count of active filters on the one button of the phone layout", () => {
    expect(bar(mk(3, { 0: "x", 1: "x" }), { layout: "compact" })).toContain("Filters (2)");
    expect(bar(mk(3), { layout: "compact" })).toContain(">Filters<");
  });

  it("has sort and view options at the right", () => {
    const out = bar(mk(1), {
      sort: { value: "n", options: [{ value: "n", label: "Newest" }], onChange: () => undefined },
      viewOptions: [{ id: "d", label: "Density", value: "a", options: [{ value: "a", label: "Roomy" }], onChange: () => undefined }],
    });
    expect(out).toContain("Newest");
    expect(out).toContain('aria-label="View options"');
  });

  // A trigger named by its value alone was read as "auth.login, button".
  const names = (out: string) => {
    const esc = (x: string) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return Array.from(out.matchAll(/<button[^>]*aria-labelledby="([^"]+)"[^>]*>/g), (m) =>
      m[1].split(" ").map((id) => out.match(new RegExp(`id="${esc(id)}"[^>]*>([^<]*)<`))?.[1] ?? "?").join(" "));
  };

  it("names each filter, folded or not, and the sort by their labels, then their values", () => {
    const out = bar(mk(6, { 1: "x" }), {
      defaultMoreOpen: true,
      sort: { value: "n", options: [{ value: "n", label: "Newest" }], onChange: () => undefined },
    });
    expect(names(out)).toEqual([
      "Filter0 All Filter0", "Filter1 Ex", "Filter2 All Filter2", "Filter3 All Filter3",
      "Sort by Newest",
      "Filter4 All Filter4", "Filter5 All Filter5",
    ]);
  });

  it("names every Select of the phone sheet by its row label too", () => {
    const src = readFileSync(path.join(__dirname, "filter-bar.tsx"), "utf8");
    const selects = src.match(/<Select\b[\s\S]*?\/>/g) ?? [];
    expect(selects.length).toBe(5);
    for (const sel of selects) expect(sel).toMatch(/aria-label(ledby)?=\{/);
    expect(src.match(/aria-labelledby=\{labelId\}/g)?.length).toBe(3);
    expect(src).toContain("<Label id={labelId} htmlFor={id}");
    // A label's click does not open the Radix menu (it opens on pointerdown or a
    // key): the comment must not promise otherwise.
    expect(src).not.toMatch(/click on the label still opens/);
  });
});

describe("SidePanel", () => {
  const panel = (props: Record<string, unknown> = {}, ...children: ReactNode[]) =>
    html(h(SidePanel, { open: true, onClose: () => undefined, title: "Run 7", placement: "inline", ...props }, ...children));

  it("is a non-modal dialog named by its title", () => {
    const out = panel({}, "BODY");
    expect(out).toContain('role="dialog"');
    expect(out).toContain('aria-modal="false"');
    expect(out).toMatch(/aria-labelledby="([^"]+)"[\s\S]*<h2 id="\1"[^>]*>Run 7</);
    expect(out).toContain("BODY");
  });

  it("draws nothing when closed", () => {
    expect(panel({ open: false })).toBe("");
  });

  it("has a named close button, and previous and next only when given", () => {
    expect(panel()).toContain('aria-label="Close panel"');
    expect(panel()).not.toContain("Previous item");
    const nav = panel({ onPrevious: () => undefined, onNext: () => undefined });
    expect(nav).toContain('aria-label="Previous item"');
    expect(nav).toContain('aria-label="Next item"');
  });

  it("shows the status slot and the footer", () => {
    const out = panel({ status: "PILL", footer: "ACTION" });
    expect(out).toContain("PILL");
    expect(out).toContain("<footer");
    expect(out).toContain("ACTION");
  });

  it("shows a skeleton with a status role while loading, and no footer", () => {
    const out = panel({ state: "loading", footer: "ACTION" }, "BODY");
    expect(out).toContain('role="status"');
    expect(out).toContain('aria-busy="true"');
    expect(out).not.toContain("BODY");
    expect(out).not.toContain("ACTION");
  });

  it("announces an error as an alert and says when the item is gone", () => {
    expect(panel({ state: "error" })).toContain('role="alert"');
    expect(panel({ state: "notFound" })).toContain("no longer exists");
    expect(panel({ state: "error", errorContent: "MY ERROR" })).toContain("MY ERROR");
  });

  it("is a full-screen sheet on a phone and a 480px column from 768px", () => {
    const out = panel({ placement: "overlay" });
    expect(out).toContain("fixed inset-0");
    expect(out).toContain("md:w-[30rem]");
    expect(out).toContain("md:right-0");
  });
});
