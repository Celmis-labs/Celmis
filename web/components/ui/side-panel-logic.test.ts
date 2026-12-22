import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import {
  inertTargets, panelKeyAction, pickReturnTarget, scrollsMore, shiftTabWraps, tabStops, type StopCandidate, type TreeLike,
} from "@/components/ui/side-panel-logic";

describe("panelKeyAction", () => {
  it("Esc closes", () => {
    expect(panelKeyAction({ key: "Escape" })).toBe("close");
  });

  it("the arrows go to the previous and the next item", () => {
    expect(panelKeyAction({ key: "ArrowLeft" })).toBe("previous");
    expect(panelKeyAction({ key: "ArrowRight" })).toBe("next");
  });

  it("not while typing", () => {
    for (const tagName of ["INPUT", "TEXTAREA", "SELECT"]) {
      expect(panelKeyAction({ key: "ArrowLeft", target: { tagName } }), tagName).toBeNull();
    }
    expect(panelKeyAction({ key: "ArrowRight", target: { tagName: "DIV", isContentEditable: true } })).toBeNull();
  });

  it("Esc still closes from a text field", () => {
    expect(panelKeyAction({ key: "Escape", target: { tagName: "INPUT" } })).toBe("close");
  });

  it("not inside a widget that owns the arrows, with a modifier, or when somebody handled the key", () => {
    expect(panelKeyAction({ key: "ArrowRight", inArrowWidget: true })).toBeNull();
    expect(panelKeyAction({ key: "ArrowRight", shiftKey: true })).toBeNull();
    expect(panelKeyAction({ key: "ArrowRight", metaKey: true })).toBeNull();
    expect(panelKeyAction({ key: "Escape", defaultPrevented: true })).toBeNull();
    expect(panelKeyAction({ key: "ArrowLeft", defaultPrevented: true })).toBeNull();
  });

  it("ignores other keys", () => {
    for (const key of ["ArrowUp", "ArrowDown", "j", "Enter", "x"]) expect(panelKeyAction({ key }), key).toBeNull();
  });
});

describe("pickReturnTarget", () => {
  const on = { isConnected: true };
  const other = { isConnected: true };
  const gone = { isConnected: false };
  const body = { isConnected: true };

  it("the element the page named wins, read at close", () => {
    expect(pickReturnTarget(on, other, body)).toBe(on);
  });

  it("without a named one, the opener gets focus back", () => {
    expect(pickReturnTarget(null, other, body)).toBe(other);
  });

  it("a removed or body element is skipped, falling back to the opener", () => {
    expect(pickReturnTarget(gone, other, body)).toBe(other);
    expect(pickReturnTarget(null, body, body)).toBeNull();
    expect(pickReturnTarget(gone, gone, body)).toBeNull();
  });
});

describe("FilterBar sheet focus", () => {
  it("hands focus back to the Filters button itself on close", () => {
    const src = readFileSync(join(__dirname, "filter-bar.tsx"), "utf8");
    expect(src).toMatch(/ref=\{sheetTrigger\}/);
    expect(src).toMatch(/onCloseAutoFocus=\{[^}]*preventDefault\(\)[^}]*sheetTrigger\.current\?\.focus\(\)/);
  });
});

interface Node extends TreeLike<Node> {
  name: string;
}
const node = (name: string, kids: Node[] = [], tagName = "DIV"): Node => {
  const n: Node = {
    name,
    tagName,
    children: kids,
    contains: (other: Node): boolean => other === n || kids.some((k) => k.contains(other)),
  };
  return n;
};

describe("inertTargets: the page under a phone's full-screen panel", () => {
  const panel = node("panel", [node("close", [], "BUTTON")]);
  const list = node("list");
  const footer = node("footer");
  const main = node("main", [list, panel]);
  const shell = node("shell", [node("sidebar"), main, footer]);
  const toaster = node("toaster", [], "SECTION");
  const fab = node("fab", [], "BUTTON");
  const body = node("body", [shell, toaster, fab, node("s", [], "SCRIPT")]);
  const names = () => inertTargets(body, [panel, toaster]).map((n) => n.name).sort();

  it("makes everything around the panel inert: the list, the sidebar, the footer links, the floating button", () => {
    expect(names()).toEqual(["fab", "footer", "list", "sidebar"]);
  });

  it("never the panel, the wrappers it sits in, or the toaster, so toasts are still read and dismissed", () => {
    for (const kept of ["panel", "close", "main", "shell", "toaster"]) expect(names()).not.toContain(kept);
  });

  it("leaves scripts alone", () => {
    expect(names()).not.toContain("s");
  });
});

describe("tabStops: where a Tab wrap in a modal panel may land", () => {
  // body > p (text only), footer > approve, reject
  const stop = (node: string, o: Partial<StopCandidate<string>> = {}): StopCandidate<string> => ({
    node, control: false, tabIndex: -1, scroller: false, ...o,
  });
  const inside: Record<string, string[]> = { body: ["p", "link"], tabs: ["tab1", "tab2", "tab3"] };
  const contains = (outer: string, inner: string) => (inside[outer] ?? []).includes(inner);

  it("counts a scrolling body with nothing focusable in it, as Chrome does", () => {
    const nodes = [
      stop("close", { control: true, tabIndex: 0 }),
      stop("body", { scroller: true }),
      stop("p"),
      stop("approve", { control: true, tabIndex: 0 }),
    ];
    expect(tabStops(nodes, contains)).toEqual(["close", "body", "approve"]);
  });

  it("not a scrolling body that has a control in it: Tab goes to the control", () => {
    const nodes = [
      stop("close", { control: true, tabIndex: 0 }),
      stop("body", { scroller: true }),
      stop("link", { control: true, tabIndex: 0 }),
    ];
    expect(tabStops(nodes, contains)).toEqual(["close", "link"]);
  });

  it("skips the roving items of a tab list or radio group that Tab passes over", () => {
    const nodes = [
      stop("close", { control: true, tabIndex: 0 }),
      stop("tabs"),
      stop("tab1", { control: true, tabIndex: -1 }),
      stop("tab2", { control: true, tabIndex: 0 }),
      stop("tab3", { control: true, tabIndex: -1 }),
    ];
    expect(tabStops(nodes, contains)).toEqual(["close", "tab2"]);
  });
});

describe("scrollsMore", () => {
  const box = { overflowX: "visible", overflowY: "auto", scrollWidth: 300, clientWidth: 300, scrollHeight: 900, clientHeight: 500 };

  it("a box that scrolls and has more to show", () => {
    expect(scrollsMore(box)).toBe(true);
    expect(scrollsMore({ ...box, overflowY: "visible", overflowX: "scroll", scrollWidth: 400 })).toBe(true);
  });

  it("not one whose content fits, or that does not scroll", () => {
    expect(scrollsMore({ ...box, scrollHeight: 500 })).toBe(false);
    expect(scrollsMore({ ...box, overflowY: "hidden" })).toBe(false);
  });
});

describe("shiftTabWraps: Shift+Tab stays inside a modal panel", () => {
  const panel = "panel";
  const stops = ["prev", "next", "close", "save"];

  it("from the first stop, or from the panel itself, it goes round to the last", () => {
    expect(shiftTabWraps(stops, "prev", panel)).toBe(true);
    expect(shiftTabWraps(stops, panel, panel)).toBe(true);
    expect(shiftTabWraps([], "x", panel)).toBe(true);
  });

  it("anywhere else the browser moves focus back as usual", () => {
    expect(shiftTabWraps(stops, "next", panel)).toBe(false);
    expect(shiftTabWraps(stops, "save", panel)).toBe(false);
  });
});

describe("SidePanel source", () => {
  const src = readFileSync(join(__dirname, "side-panel.tsx"), "utf8");

  it("crossing 768px while open only adds or removes the inert marks, never moves focus", () => {
    // The effect that moves focus in and back out does not depend on `modal`;
    // the one that marks the page inert does.
    expect(src).toMatch(/panel\?\.focus\(\{ preventScroll: true \}\);[\s\S]*?\}, \[open, inline, returnFocusRef\]\);/);
    expect(src).toMatch(/inertMarks\.current = markInert\(panel\);[\s\S]*?\}, \[open, modal\]\);/);
    expect(src).not.toMatch(/\[open, inline, modal, returnFocusRef\]/);
  });

  it("a Tab past the last stop, whatever the browser takes it to be, lands on an end marker that wraps to the first", () => {
    expect(src).toMatch(/\{modal && \([\s\S]*?\[END_MARKER\][\s\S]*?tabIndex=\{0\}[\s\S]*?focusFirstOf\(panelStops\(panel\), panel\)/);
  });
});
