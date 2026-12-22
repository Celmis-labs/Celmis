import { describe, expect, it } from "vitest";

import {
  activeIndex, buildGroups, enterAction, flattenGroups, GROUP_LIMIT, isComposingKey, isPaletteShortcut,
  paletteShortcutAction, paletteStep, rankItems, repoHref, scoreItem, settledEnter, waitingEnter,
  type PaletteItem,
} from "./search";

const page = (label: string, hint?: string, href = `/${label.toLowerCase().replace(/\W+/g, "-")}`): PaletteItem =>
  ({ id: `page:${href}`, group: "pages", label, hint, keywords: [href], href });
const repo = (name: string, slug = name): PaletteItem =>
  ({ id: `repo:${slug}`, group: "repos", label: name, keywords: [slug], href: "/repositories" });
const pr = (n: number, title: string): PaletteItem =>
  ({ id: `pr:${n}`, group: "prs", label: `#${n} ${title}`, href: "/pull-requests" });

const labels = (items: readonly PaletteItem[]) => items.map((i) => i.label);

describe("rankItems", () => {
  const pages = [
    page("Review settings", "Code review"),
    page("Settings"),
    page("Account", "Settings"),
    page("Model Catalog", "Settings", "/settings/models"),
    page("Job queue", "Monitoring", "/admin/jobs"),
  ];

  it("returns everything, in order, for an empty query", () => {
    expect(rankItems(pages, "")).toEqual(pages);
    expect(rankItems(pages, "   ")).toEqual(pages);
  });

  it("puts the exact name first, then names that start with it, then the rest", () => {
    expect(labels(rankItems(pages, "settings"))).toEqual([
      "Settings",          // the name itself
      "Review settings",   // a word of the name
      "Account",           // only the section is called that
      "Model Catalog",
    ]);
  });

  it("ranks the start of the name above the start of a later word", () => {
    const items = [page("Code access"), page("Access requests")];
    expect(labels(rankItems(items, "acc"))).toEqual(["Access requests", "Code access"]);
  });

  it("ranks a word start above a match inside a word", () => {
    const items = [page("Subsections"), page("Job section")];
    expect(labels(rankItems(items, "sec"))).toEqual(["Job section", "Subsections"]);
  });

  it("finds a page by its route when the name does not say it", () => {
    expect(labels(rankItems(pages, "admin/jobs"))).toEqual(["Job queue"]);
  });

  it("needs every word to match somewhere", () => {
    expect(labels(rankItems(pages, "review settings"))).toEqual(["Review settings"]);
    expect(labels(rankItems(pages, "model settings"))).toEqual(["Model Catalog"]);
    expect(rankItems(pages, "settings zebra")).toEqual([]);
  });

  it("ignores case and accents, both ways", () => {
    const items = [page("Налаштування"), page("Référentiel")];
    expect(labels(rankItems(items, "НАЛАШ"))).toEqual(["Налаштування"]);
    expect(labels(rankItems(items, "referentiel"))).toEqual(["Référentiel"]);
    expect(labels(rankItems([page("Referentiel")], "référ"))).toEqual(["Referentiel"]);
  });

  it("keeps the incoming order between equal matches", () => {
    const items = [repo("acme/web"), repo("acme/api"), repo("acme/docs")];
    expect(labels(rankItems(items, "acme"))).toEqual(["acme/web", "acme/api", "acme/docs"]);
  });

  it("matches an alias as strongly as the name, without showing it", () => {
    const account: PaletteItem = { ...page("Account", "Settings"), aliases: ["Settings"] };
    const items = [page("Review settings", "Code review"), page("Model Catalog", "Settings"), account];
    expect(labels(rankItems(items, "settings"))).toEqual([
      "Account", "Review settings", "Model Catalog",
    ]);
    expect(scoreItem(account, ["settings"])).toBe(0);
    expect(scoreItem(account, ["acc"])).toBe(1);
  });

  it("says no match with Infinity", () => {
    expect(scoreItem(page("Dashboard"), ["zzz"])).toBe(Number.POSITIVE_INFINITY);
    expect(scoreItem(page("Dashboard"), ["dashboard"])).toBe(0);
  });
});

describe("buildGroups", () => {
  const source = {
    pages: [page("Dashboard"), page("Repositories"), page("Settings")],
    repos: [repo("acme/web"), repo("acme/settings-service")],
    prs: [pr(12, "Fix login"), pr(13, "Add settings page")],
  };

  it("keeps the order pages, repositories, pull requests", () => {
    expect(buildGroups(source, "").map((g) => g.id)).toEqual(["pages", "repos", "prs"]);
  });

  it("leaves out a group with nothing in it", () => {
    expect(buildGroups(source, "acme").map((g) => g.id)).toEqual(["repos", "prs"]);
    expect(buildGroups({ pages: [], repos: [], prs: [] }, "")).toEqual([]);
  });

  it("does not filter pull requests again: the server searched them", () => {
    const groups = buildGroups(source, "zzz-matches-nothing-here");
    expect(groups.map((g) => g.id)).toEqual(["prs"]);
    expect(labels(groups[0].items)).toEqual(["#12 Fix login", "#13 Add settings page"]);
  });

  it("caps each group once something is typed", () => {
    const many = {
      pages: Array.from({ length: 30 }, (_, i) => page(`Page ${i}`)),
      repos: Array.from({ length: 30 }, (_, i) => repo(`acme/page-${i}`)),
      prs: Array.from({ length: 30 }, (_, i) => pr(i, "page")),
    };
    const groups = buildGroups(many, "page");
    expect(groups.map((g) => g.items.length)).toEqual(
      [GROUP_LIMIT.pages, GROUP_LIMIT.repos, GROUP_LIMIT.prs]);
  });

  it("shows the given page list whole before anything is typed", () => {
    const many = { pages: Array.from({ length: 11 }, (_, i) => page(`Page ${i}`)), repos: [], prs: [] };
    expect(buildGroups(many, "")[0].items).toHaveLength(11);
  });

  it("flattens in the order the groups are drawn", () => {
    const flat = flattenGroups(buildGroups(source, "settings"));
    expect(labels(flat)).toEqual([
      "Settings", "acme/settings-service", "#12 Fix login", "#13 Add settings page",
    ]);
  });
});

describe("paletteStep", () => {
  it("moves down and up, wrapping", () => {
    expect(paletteStep("ArrowDown", 0, 3)).toEqual({ active: 1, pick: false, handled: true });
    expect(paletteStep("ArrowDown", 2, 3).active).toBe(0);
    expect(paletteStep("ArrowUp", 0, 3).active).toBe(2);
    expect(paletteStep("ArrowUp", 2, 3).active).toBe(1);
  });

  it("jumps with Home and End", () => {
    expect(paletteStep("Home", 2, 3).active).toBe(0);
    expect(paletteStep("End", 0, 3).active).toBe(2);
  });

  it("opens the highlighted row on Enter", () => {
    expect(paletteStep("Enter", 1, 3)).toEqual({ active: 1, pick: true, handled: true });
  });

  it("clamps a highlight left over from a longer list", () => {
    expect(paletteStep("Enter", 9, 3)).toEqual({ active: 2, pick: true, handled: true });
    expect(paletteStep("ArrowDown", 9, 3).active).toBe(0);
  });

  it("picks nothing from an empty list, and still keeps the arrows off the caret", () => {
    expect(paletteStep("Enter", 0, 0)).toEqual({ active: 0, pick: false, handled: false });
    expect(paletteStep("ArrowDown", 0, 0)).toEqual({ active: 0, pick: false, handled: true });
  });

  it("leaves typing keys and Escape to the field and the dialog", () => {
    for (const key of ["a", "Escape", "Tab", "ArrowLeft", "ArrowRight", "Backspace"]) {
      expect(paletteStep(key, 1, 3).handled, key).toBe(false);
    }
  });
});

describe("isPaletteShortcut", () => {
  const key = (over: Partial<Parameters<typeof isPaletteShortcut>[0]> = {}) => ({
    key: "k", code: "KeyK", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, ...over,
  });
  const page = { apple: false, textField: false, richText: false };

  it("is Cmd+K or Ctrl+K", () => {
    expect(isPaletteShortcut(key({ metaKey: true }), page)).toBe(true);
    expect(isPaletteShortcut(key({ ctrlKey: true }), page)).toBe(true);
    expect(isPaletteShortcut(key({ ctrlKey: true, key: "K" }), page)).toBe(true);
  });

  it("is not K alone, nor with another modifier, nor another letter", () => {
    expect(isPaletteShortcut(key(), page)).toBe(false);
    expect(isPaletteShortcut(key({ metaKey: true, shiftKey: true }), page)).toBe(false);
    expect(isPaletteShortcut(key({ ctrlKey: true, altKey: true }), page)).toBe(false);
    expect(isPaletteShortcut(key({ metaKey: true, ctrlKey: true }), page)).toBe(false);
    expect(isPaletteShortcut(key({ metaKey: true, key: "j", code: "KeyJ" }), page)).toBe(false);
  });

  it("follows the key, not the letter a layout prints on it", () => {
    expect(isPaletteShortcut(key({ metaKey: true, key: "л" }), page)).toBe(true);
    expect(isPaletteShortcut(key({ ctrlKey: true, key: "л" }), page)).toBe(true);
  });

  it("works from a text field", () => {
    expect(isPaletteShortcut(key({ ctrlKey: true }), { ...page, textField: true })).toBe(true);
    expect(isPaletteShortcut(key({ metaKey: true }), { apple: true, textField: true, richText: false }))
      .toBe(true);
  });

  it("leaves Ctrl+K in a text field on Apple systems alone: it deletes to the end of the line", () => {
    const where = { apple: true, textField: true, richText: false };
    expect(isPaletteShortcut(key({ ctrlKey: true }), where)).toBe(false);
    expect(isPaletteShortcut(key({ ctrlKey: true }), { ...where, textField: false })).toBe(true);
  });

  it("leaves rich text alone, where the keys insert a link", () => {
    const where = { apple: false, textField: false, richText: true };
    expect(isPaletteShortcut(key({ ctrlKey: true }), where)).toBe(false);
    expect(isPaletteShortcut(key({ metaKey: true }), where)).toBe(false);
  });
});

describe("paletteShortcutAction", () => {
  const key = { key: "k", code: "KeyK", metaKey: true, ctrlKey: false, altKey: false, shiftKey: false };
  const page = { apple: true, textField: false, richText: false };

  it("toggles on the first press", () => {
    expect(paletteShortcutAction({ ...key, repeat: false }, page)).toBe("toggle");
    expect(paletteShortcutAction(key, page)).toBe("toggle");
  });

  it("swallows the auto-repeat of a held Cmd+K instead of toggling again", () => {
    // Still ours, so the browser's own Ctrl+K (its search bar) stays off.
    expect(paletteShortcutAction({ ...key, repeat: true }, page)).toBe("swallow");
  });

  it("is nothing for a key that is not the shortcut, repeated or not", () => {
    expect(paletteShortcutAction({ ...key, metaKey: false }, page)).toBeNull();
    expect(paletteShortcutAction({ ...key, metaKey: false, repeat: true }, page)).toBeNull();
  });
});

describe("isComposingKey", () => {
  it("is a key of an IME composition while it is composing", () => {
    expect(isComposingKey({ isComposing: true, keyCode: 13 })).toBe(true);
  });

  it("is the Enter that commits a composition in Safari, which says it is not composing", () => {
    // WebKit sends that Enter after compositionend: isComposing false, keyCode 229.
    expect(isComposingKey({ isComposing: false, keyCode: 229 })).toBe(true);
  });

  it("is not a plain Enter or arrow", () => {
    expect(isComposingKey({ isComposing: false, keyCode: 13 })).toBe(false);
    expect(isComposingKey({ isComposing: false, keyCode: 40 })).toBe(false);
  });
});

describe("repoHref", () => {
  it("opens the repository's own page, with the slug encoded", () => {
    expect(repoHref("demo-shop")).toBe("/repositories/demo-shop");
    expect(repoHref("a b/c")).toBe("/repositories/a%20b%2Fc");
  });
});

describe("activeIndex", () => {
  const before = [page("Audit log"), pr(1, "old answer"), pr(2, "old answer")];

  it("starts on the first row", () => {
    expect(activeIndex(before, null)).toBe(0);
  });

  it("follows the highlighted row when rows arrive above or around it", () => {
    // The pull-request answer replaced the rows: #2 is now the first PR row,
    // not the third row. A position would open whatever moved into it.
    const after = [page("Audit log"), pr(9, "new"), pr(2, "old answer"), pr(3, "new")];
    expect(activeIndex(after, "pr:2")).toBe(2);
  });

  it("goes back to the first row when the highlighted row is gone", () => {
    expect(activeIndex([page("Audit log"), pr(9, "new")], "pr:2")).toBe(0);
    expect(activeIndex([], "pr:2")).toBe(0);
  });
});

describe("enterAction", () => {
  const settled = { prsSettled: true, reposSettled: true };
  const searching = { prsSettled: false, reposSettled: true };

  it("opens a page or a repository at once: they are matched against the field as it is", () => {
    expect(enterAction(page("Audit log"), searching)).toBe("go");
    expect(enterAction(repo("acme/shop"), searching)).toBe("go");
    expect(enterAction(page("Audit log"), settled)).toBe("go");
  });

  it("waits on a pull-request row from the previous answer", () => {
    expect(enterAction(pr(1, "old"), searching)).toBe("wait");
    expect(enterAction(pr(1, "new"), settled)).toBe("go");
  });

  it("waits when nothing is shown yet but an answer is on its way", () => {
    expect(enterAction(undefined, searching)).toBe("wait");
    expect(enterAction(undefined, { prsSettled: true, reposSettled: false })).toBe("wait");
  });

  it("does nothing when nothing is shown and nothing is coming", () => {
    expect(enterAction(undefined, settled)).toBe("none");
  });
});

describe("waitingEnter and settledEnter", () => {
  const audit = page("Audit log");

  it("opens the row the reader chose when the answer still has it", () => {
    const before = [audit, pr(1, "old"), pr(2, "old")];
    const waiting = waitingEnter(before, "pr:2");
    expect(waiting).toEqual({ key: "pr:2" });
    expect(settledEnter([audit, pr(9, "new"), pr(2, "old")], waiting)?.id).toBe("pr:2");
  });

  it("opens nothing when the answer dropped the chosen row, not the first row instead", () => {
    const waiting = waitingEnter([audit, pr(1, "old"), pr(2, "old")], "pr:2");
    expect(settledEnter([audit, pr(9, "new")], waiting)).toBeUndefined();
    expect(settledEnter([], waiting)).toBeUndefined();
  });

  it("opens the answer's first row when no row was chosen", () => {
    // Typed, then Enter at once: the highlight was the first row by default.
    const waiting = waitingEnter([pr(1, "old")], null);
    expect(waiting).toEqual({ key: null });
    expect(settledEnter([pr(9, "new"), pr(1, "old")], waiting)?.id).toBe("pr:9");
  });

  it("opens the answer's first row when Enter came before any row was drawn", () => {
    const waiting = waitingEnter([], null);
    expect(settledEnter([pr(9, "new")], waiting)?.id).toBe("pr:9");
    expect(settledEnter([], waiting)).toBeUndefined();
  });

  it("treats a chosen row that was already gone as no choice: the highlight was on the first row", () => {
    const waiting = waitingEnter([pr(9, "new")], "pr:2");
    expect(waiting).toEqual({ key: null });
    expect(settledEnter([pr(9, "new")], waiting)?.id).toBe("pr:9");
  });
});
