import { describe, expect, it } from "vitest";

import { pickReturnTarget } from "./return-focus";

const el = (isConnected = true) => ({ isConnected });

describe("pickReturnTarget", () => {
  it("prefers the element it was told about", () => {
    const told = el();
    expect(pickReturnTarget(told, el(), el())).toBe(told);
  });

  it("falls back to what was focused when the dialog opened", () => {
    const active = el();
    expect(pickReturnTarget(null, active, el())).toBe(active);
  });

  it("skips an element that left the page, and the page body", () => {
    const body = el();
    const gone = el(false);
    const live = el();
    expect(pickReturnTarget(gone, live, body)).toBe(live);
    expect(pickReturnTarget(null, body, body)).toBeNull();
    expect(pickReturnTarget(gone, gone, body)).toBeNull();
  });
});

describe("pickReturnTarget with a fallback", () => {
  const el = (isConnected = true) => ({ isConnected });
  it("uses the fallback when the opener and the told element are gone", () => {
    const fallback = el();
    expect(pickReturnTarget(el(false), el(false), el(), fallback)).toBe(fallback);
  });
  it("prefers a live opener over the fallback", () => {
    const active = el();
    expect(pickReturnTarget(null, active, el(), el())).toBe(active);
  });
  it("skips a fallback that is not on the page either", () => {
    expect(pickReturnTarget(null, null, el(), el(false))).toBeNull();
  });
});
