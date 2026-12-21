import { describe, expect, it } from "vitest";

import { focusReturnTarget, type FocusCandidate } from "@/components/ui/focus-return";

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
