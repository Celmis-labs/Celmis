import { describe, expect, it } from "vitest";

import { isSlashShortcut, scrollPaddingFor, type SlashPress } from "./a11y-keys";

const press = (over: Partial<SlashPress> = {}): SlashPress => ({
  key: "/", metaKey: false, ctrlKey: false, altKey: false, ...over,
});

describe("scrollPaddingFor", () => {
  it("keeps the tallest bar plus a gap clear", () => {
    expect(scrollPaddingFor([58, 64])).toBe("80px");
    expect(scrollPaddingFor([57.4], 10)).toBe("68px");
  });

  it("asks for no padding when no bar is on screen", () => {
    expect(scrollPaddingFor([])).toBe("");
    // A bar in a hidden tab measures 0.
    expect(scrollPaddingFor([0, 0])).toBe("");
  });
});

describe("isSlashShortcut", () => {
  it("takes a bare slash pressed outside a field", () => {
    expect(isSlashShortcut(press(), { tag: "BUTTON", editable: false })).toBe(true);
    expect(isSlashShortcut(press(), null)).toBe(true);
  });

  it("leaves a slash typed into a field alone", () => {
    expect(isSlashShortcut(press(), { tag: "INPUT", editable: false })).toBe(false);
    expect(isSlashShortcut(press(), { tag: "textarea", editable: false })).toBe(false);
    expect(isSlashShortcut(press(), { tag: "DIV", editable: true })).toBe(false);
  });

  it("ignores other keys, modified slashes and handled presses", () => {
    expect(isSlashShortcut(press({ key: "?" }), null)).toBe(false);
    expect(isSlashShortcut(press({ metaKey: true }), null)).toBe(false);
    expect(isSlashShortcut(press({ ctrlKey: true }), null)).toBe(false);
    expect(isSlashShortcut(press({ altKey: true }), null)).toBe(false);
    expect(isSlashShortcut(press({ defaultPrevented: true }), null)).toBe(false);
  });
});
