import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { inertTargets, panelKeyAction, pickReturnTarget, trapTabTarget, type TreeLike } from "@/components/ui/side-panel-logic";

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

describe("trapTabTarget: Tab stays inside a modal panel", () => {
  const panel = "panel";
  const controls = ["prev", "next", "close", "save"];

  it("Tab on the last control goes back to the first", () => {
    expect(trapTabTarget(controls, "save", false, panel)).toBe("prev");
  });

  it("Shift+Tab on the first control, or on the panel itself, goes to the last", () => {
    expect(trapTabTarget(controls, "prev", true, panel)).toBe("save");
    expect(trapTabTarget(controls, panel, true, panel)).toBe("save");
  });

  it("in between, the browser moves focus as usual", () => {
    expect(trapTabTarget(controls, "next", false, panel)).toBeNull();
    expect(trapTabTarget(controls, "close", true, panel)).toBeNull();
    expect(trapTabTarget(controls, panel, false, panel)).toBeNull();
  });

  it("focus that slipped outside comes back in, and a panel with no controls keeps it", () => {
    expect(trapTabTarget(controls, "elsewhere", false, panel)).toBe("prev");
    expect(trapTabTarget(controls, null, true, panel)).toBe("save");
    expect(trapTabTarget([], "x", false, panel)).toBe(panel);
  });
});
