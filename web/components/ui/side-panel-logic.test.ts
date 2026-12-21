import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { panelKeyAction, pickReturnTarget } from "@/components/ui/side-panel-logic";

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
