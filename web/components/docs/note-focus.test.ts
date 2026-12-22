import { describe, expect, it } from "vitest";

import { focusWasLost } from "./note-focus";

const el = (isConnected = true, rects = 1) => ({ isConnected, getClientRects: () => ({ length: rects }) });

describe("focusWasLost", () => {
  const body = el();

  it("is lost on the body or on nothing", () => {
    expect(focusWasLost(body, body)).toBe(true);
    expect(focusWasLost(null, body)).toBe(true);
  });

  it("is lost on a control that was removed (the graph replaced by the note)", () => {
    expect(focusWasLost(el(false), body)).toBe(true);
  });

  it("is lost on a control that is hidden (the contents closed below lg)", () => {
    expect(focusWasLost(el(true, 0), body)).toBe(true);
  });

  it("stays on a control still on screen (the tree beside the note)", () => {
    expect(focusWasLost(el(), body)).toBe(false);
  });
});
