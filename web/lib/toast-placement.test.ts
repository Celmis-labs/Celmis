import { describe, expect, it } from "vitest";

import { openPanelFooter, reportOpenPanel, TOAST_GAP, toastPlacement } from "./toast-placement";

describe("toastPlacement", () => {
  it("top-right with no side panel open, away from the agent launcher and chat panel at the bottom-right", () => {
    expect(toastPlacement(null)).toEqual({ position: "top-right" });
  });

  it("bottom-left while a side panel is open, off its header at the top-right", () => {
    expect(toastPlacement(61).position).toBe("bottom-left");
  });

  it("just above the panel footer as measured, also when its buttons wrap to a second row", () => {
    const oneRow = toastPlacement(61);
    expect(oneRow.offset).toEqual({ bottom: `${61 + TOAST_GAP}px` });
    expect(oneRow.mobileOffset).toEqual(oneRow.offset);
    expect(toastPlacement(100.4).mobileOffset).toEqual({ bottom: `${101 + TOAST_GAP}px` });
  });

  it("near the bottom edge when the panel has no footer", () => {
    expect(toastPlacement(0).offset).toEqual({ bottom: `${TOAST_GAP}px` });
  });
});

describe("the open panels", () => {
  it("follow what each panel reports, the tallest footer winning, until the last one closes", () => {
    const a = Symbol("a");
    const b = Symbol("b");
    expect(openPanelFooter()).toBeNull();
    reportOpenPanel(a, 61);
    reportOpenPanel(b, 0);
    expect(openPanelFooter()).toBe(61);
    reportOpenPanel(a, 100);
    expect(openPanelFooter()).toBe(100);
    reportOpenPanel(a, null);
    expect(openPanelFooter()).toBe(0);
    reportOpenPanel(b, null);
    expect(openPanelFooter()).toBeNull();
  });
});
