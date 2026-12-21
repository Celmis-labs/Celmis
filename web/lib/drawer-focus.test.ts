import { describe, expect, it } from "vitest";

import { mustSteer, nextStop } from "@/lib/drawer-focus";

describe("Tab inside the open drawer", () => {
  it("goes round at both ends", () => {
    expect(nextStop(4, 5, false)).toBe(0);
    expect(nextStop(0, 5, true)).toBe(4);
    expect(nextStop(2, 5, false)).toBe(3);
    expect(nextStop(2, 5, true)).toBe(1);
  });

  it("brings focus that left the panel back to its first or last stop", () => {
    expect(nextStop(-1, 5, false)).toBe(0);
    expect(nextStop(-1, 5, true)).toBe(4);
    expect(mustSteer(-1, 5, false)).toBe(true);
  });

  it("steers only at the edges, and leaves the browser's order alone between them", () => {
    expect(mustSteer(4, 5, false)).toBe(true);
    expect(mustSteer(0, 5, true)).toBe(true);
    expect(mustSteer(2, 5, false)).toBe(false);
    expect(mustSteer(0, 5, false)).toBe(false);
  });

  it("does nothing in a panel with nothing to focus", () => {
    expect(nextStop(-1, 0, false)).toBe(-1);
    expect(mustSteer(-1, 0, false)).toBe(false);
  });
});
