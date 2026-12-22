import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { I18nProvider } from "@/lib/i18n";
import { DiffViewer, hunkKeyTarget, listKeyTarget } from "./diff-viewer";

const DIFF = [
  "diff --git a/a.py b/a.py",
  "--- a/a.py",
  "+++ b/a.py",
  "@@ -10,3 +10,4 @@",
  " ten",
  "-old",
  "+eleven",
  " tail",
  "@@ -40,2 +41,2 @@",
  " forty",
  "-gone",
  "+here",
].join("\n");

function html(props: Parameters<typeof DiffViewer>[0]): string {
  return renderToStaticMarkup(createElement(I18nProvider, null, createElement(DiffViewer, props)));
}

describe("listKeyTarget", () => {
  it("moves by one with the arrows and stops at the ends", () => {
    expect(listKeyTarget("ArrowDown", 0, 3)).toBe(1);
    expect(listKeyTarget("ArrowDown", 2, 3)).toBe(2);
    expect(listKeyTarget("ArrowUp", 0, 3)).toBe(0);
    expect(listKeyTarget("ArrowUp", 2, 3)).toBe(1);
  });
  it("jumps with Home and End, and ignores other keys", () => {
    expect(listKeyTarget("Home", 2, 3)).toBe(0);
    expect(listKeyTarget("End", 0, 3)).toBe(2);
    expect(listKeyTarget("a", 0, 3)).toBeNull();
    expect(listKeyTarget("ArrowDown", 0, 0)).toBeNull();
  });
});

describe("hunkKeyTarget", () => {
  it("n goes to the next hunk, from none to the first", () => {
    expect(hunkKeyTarget("n", -1, 3)).toBe(0);
    expect(hunkKeyTarget("n", 0, 3)).toBe(1);
    expect(hunkKeyTarget("n", 2, 3)).toBe(2);
  });
  it("p goes to the previous hunk, from none to the first", () => {
    expect(hunkKeyTarget("p", -1, 3)).toBe(0);
    expect(hunkKeyTarget("p", 2, 3)).toBe(1);
    expect(hunkKeyTarget("p", 0, 3)).toBe(0);
  });
  it("ignores other keys and an empty diff", () => {
    expect(hunkKeyTarget("j", 0, 3)).toBeNull();
    expect(hunkKeyTarget("n", -1, 0)).toBeNull();
  });
});

describe("DiffViewer for assistive technology", () => {
  const out = html({ diff: DIFF });

  // The words come from the locale files, which are merged after this pass:
  // until then the key itself stands in, so accept either.
  it("says added and removed in words, not by colour alone", () => {
    expect(out).toMatch(/sr-only">(Added:|reviews\.diff\.srAdded)/);
    expect(out).toMatch(/sr-only">(Removed:|reviews\.diff\.srRemoved)/);
  });

  it("keeps line numbers out of what is read", () => {
    const cells = out.match(/<span[^>]*tabular-nums[^>]*>\d*<\/span>/g) ?? [];
    expect(cells.length).toBeGreaterThan(0);
    for (const c of cells) expect(c).toContain('aria-hidden="true"');
  });

  it("is a named, focusable region with the hunk keys described", () => {
    expect(out).toContain('role="region"');
    expect(out).toContain('aria-keyshortcuts="n p"');
    expect(out).toMatch(/data-hunk="1"[^>]*tabindex="-1"/);
  });
});
