import { describe, expect, it, vi } from "vitest";

import { draftAfterSend, sendFinished } from "./draft";
import { formatWhen } from "./format-when";
import { confirmOpener, focusTarget } from "./return-focus";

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

describe("sendFinished", () => {
  it("is not finished when done follows an error", () => {
    // Server order for a failed send: error, then done.
    const finished = sendFinished(true, true);
    expect(finished).toBe(false);
    expect(draftAfterSend("", "why?", finished)).toBe("why?");
  });
  it("is finished on done alone", () => {
    expect(sendFinished(true, false)).toBe(true);
    expect(sendFinished(false, false)).toBe(false);
  });
});

describe("confirmOpener", () => {
  const el = (connected = true) => ({ isConnected: connected, focus: vi.fn() });
  it("uses the focused element when it is not in a menu", () => {
    const a = { ...el(), closest: () => null };
    expect(confirmOpener(a, () => null)).toBe(a);
  });
  it("uses the menu trigger for a menu item", () => {
    const trigger = el();
    const item = { ...el(), closest: () => ({ getAttribute: () => "t1" }) };
    expect(confirmOpener(item, (id) => (id === "t1" ? trigger : null))).toBe(trigger);
  });
  it("handles nothing focused", () => {
    expect(confirmOpener(null, () => null)).toBeNull();
  });
});
