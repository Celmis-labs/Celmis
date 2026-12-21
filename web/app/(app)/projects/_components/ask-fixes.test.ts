import { describe, expect, it, vi } from "vitest";

import { draftAfterSend } from "./draft";
import { formatWhen } from "./format-when";
import { focusTarget } from "./return-focus";

describe("draftAfterSend", () => {
  it("gives the text back when the send did not finish", () => {
    expect(draftAfterSend("", "why is it slow?", false)).toBe("why is it slow?");
    expect(draftAfterSend("  ", "why is it slow?", false)).toBe("why is it slow?");
  });
  it("keeps what was typed meanwhile", () => {
    expect(draftAfterSend("next", "old", false)).toBe("next");
  });
  it("leaves the box alone after a finished send", () => {
    expect(draftAfterSend("", "old", true)).toBe("");
  });
});

describe("formatWhen", () => {
  const iso = "2026-12-21T15:54:00Z";
  it("follows the interface language", () => {
    expect(formatWhen(iso, "en")).not.toBe(formatWhen(iso, "uk"));
    expect(formatWhen(iso, "uk")).toMatch(/21\.12\.2026|21\.12\.26/);
  });
  it("handles empty and unreadable input", () => {
    expect(formatWhen(null, "uk")).toBe("—");
    expect(formatWhen("nope", "uk")).toBe("nope");
  });
});

describe("focusTarget", () => {
  it("returns a live opener and drops a removed one", () => {
    const live = { isConnected: true, focus: vi.fn() };
    expect(focusTarget(live)).toBe(live);
    expect(focusTarget({ isConnected: false, focus: vi.fn() })).toBeNull();
    expect(focusTarget(null)).toBeNull();
  });
});
