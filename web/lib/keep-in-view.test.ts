import { describe, expect, it } from "vitest";

import { scrollLeftToShow } from "./keep-in-view";

describe("scrollLeftToShow", () => {
  it("leaves a tab that is already in view alone", () => {
    expect(scrollLeftToShow(0, 358, 100, 80)).toBe(0);
    expect(scrollLeftToShow(40, 358, 100, 80)).toBe(40);
  });

  it("scrolls a tab past the right edge in, flush with the edge", () => {
    // The finding: "Memories" ended at 420 in a 358px row that had not moved.
    expect(scrollLeftToShow(0, 358, 330, 90)).toBe(62);
  });

  it("scrolls a tab before the left edge in, flush with the start", () => {
    expect(scrollLeftToShow(200, 358, 50, 80)).toBe(50);
  });

  it("shows the start of a tab wider than the row", () => {
    expect(scrollLeftToShow(0, 100, 150, 300)).toBe(150);
  });

  it("never goes below zero", () => {
    expect(scrollLeftToShow(10, 100, -5, 20)).toBe(0);
  });
});
