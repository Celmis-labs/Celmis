import { describe, expect, it } from "vitest";

import { focusReturnTarget, resolveOpener, type FocusCandidate } from "@/components/ui/focus-return";

const el = (over: Partial<FocusCandidate> & { attrs?: Record<string, string> } = {}): FocusCandidate => ({
  isConnected: true,
  tagName: "BUTTON",
  focus: () => {},
  getAttribute: (n) => over.attrs?.[n] ?? null,
  ...over,
});

describe("focusReturnTarget", () => {
  it("returns the opener while it is still on the page", () => {
    const opener = el();
    expect(focusReturnTarget(opener)).toBe(opener);
  });
  it("leaves Radix's default when there was no opener", () => {
    expect(focusReturnTarget(null)).toBeNull();
    expect(focusReturnTarget(undefined)).toBeNull();
  });
  it("does not return to an element that was removed", () => {
    expect(focusReturnTarget(el({ isConnected: false }))).toBeNull();
  });
  it("does not return to the page itself", () => {
    expect(focusReturnTarget(el({ tagName: "BODY" }))).toBeNull();
    expect(focusReturnTarget(el({ tagName: "HTML" }))).toBeNull();
  });
  it("does not return to a disabled or hidden element", () => {
    expect(focusReturnTarget(el({ disabled: true }))).toBeNull();
    expect(focusReturnTarget(el({ hidden: true }))).toBeNull();
    expect(focusReturnTarget(el({ attrs: { "aria-disabled": "true" } }))).toBeNull();
    expect(focusReturnTarget(el({ attrs: { "aria-hidden": "true" } }))).toBeNull();
  });
});

describe("resolveOpener", () => {
  type N = { id: string; menu: string | null };
  const nodes: Record<string, N> = {
    trigger: { id: "trigger", menu: null },
    item: { id: "item", menu: "trigger" },
    subTrigger: { id: "subTrigger", menu: "trigger" },
    subItem: { id: "subItem", menu: "subTrigger" },
    orphan: { id: "orphan", menu: "gone" },
  };
  const menuOf = (n: N) => n.menu;
  const byId = (id: string) => nodes[id] ?? null;

  it("keeps an opener that is not inside a menu", () => {
    expect(resolveOpener(nodes.trigger, menuOf, byId)).toBe(nodes.trigger);
  });
  it("stands a menu item in for the button that opened its menu", () => {
    expect(resolveOpener(nodes.item, menuOf, byId)).toBe(nodes.trigger);
  });
  it("walks up from a submenu item to the top menu's button", () => {
    expect(resolveOpener(nodes.subItem, menuOf, byId)).toBe(nodes.trigger);
  });
  it("keeps the item when its menu's button cannot be found", () => {
    expect(resolveOpener(nodes.orphan, menuOf, byId)).toBe(nodes.orphan);
  });
  it("has nothing to resolve without a focused element", () => {
    expect(resolveOpener(null, menuOf, byId)).toBeNull();
  });
});
