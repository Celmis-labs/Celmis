import { describe, expect, it } from "vitest";

import { REVEAL_MARGIN, scrollLeftToReveal } from "./section-tabs-scroll";

// The strip of a 390px phone: 16px page padding on either side.
const STRIP = { left: 16, right: 374 };

describe("scrollLeftToReveal", () => {
  it("leaves a tab that is already in view alone", () => {
    expect(scrollLeftToReveal(STRIP, { left: 20, right: 120 }, 0, 400)).toBeNull();
  });

  it("brings the last tab of a long Ukrainian row into view (/admin/usage)", () => {
    // «Використання і витрати» measured at x 343-530 with the strip ending at 374.
    const next = scrollLeftToReveal(STRIP, { left: 343, right: 530 }, 0, 400);
    expect(next).toBe(530 - 374 + REVEAL_MARGIN);
  });

  it("brings a short tab past the fold into view (/memories)", () => {
    // Only "Mem" of the tab was showing.
    expect(scrollLeftToReveal(STRIP, { left: 340, right: 430 }, 0, 300)).toBe(430 - 374 + REVEAL_MARGIN);
  });

  it("never scrolls past the end of the strip", () => {
    expect(scrollLeftToReveal(STRIP, { left: 343, right: 530 }, 0, 100)).toBe(100);
  });

  it("scrolls back for a tab left of the view", () => {
    expect(scrollLeftToReveal(STRIP, { left: -50, right: 40 }, 200, 400)).toBe(200 - 66 - REVEAL_MARGIN);
    expect(scrollLeftToReveal(STRIP, { left: -50, right: 40 }, 30, 400)).toBe(0);
  });

  it("shows the start of a tab wider than the strip", () => {
    expect(scrollLeftToReveal(STRIP, { left: 300, right: 800 }, 0, 1000)).toBe(300 - 16);
  });
});
