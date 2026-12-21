import { describe, expect, it } from "vitest";

import { AT_END_SLACK_PX, followAfterScroll, formatClock, isAtEnd, isPauseKey, levelTone, linesToText, withStableIds } from "./log-viewer-logic";

const press = (over: Partial<Parameters<typeof isPauseKey>[0]> = {}) =>
  isPauseKey({
    key: " ", ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,
    defaultPrevented: false, repeat: false, targetUsesSpace: false, ...over,
  });

describe("log viewer follow rule", () => {
  it("is at the end when the last pixel is in view, within a small slack", () => {
    expect(isAtEnd({ scrollTop: 600, clientHeight: 400, scrollHeight: 1000 })).toBe(true);
    expect(isAtEnd({ scrollTop: 600 - AT_END_SLACK_PX, clientHeight: 400, scrollHeight: 1000 })).toBe(true);
    expect(isAtEnd({ scrollTop: 600 - AT_END_SLACK_PX - 1, clientHeight: 400, scrollHeight: 1000 })).toBe(false);
  });

  it("treats content that does not overflow as at its end", () => {
    expect(isAtEnd({ scrollTop: 0, clientHeight: 400, scrollHeight: 120 })).toBe(true);
  });

  it("stops following when the person scrolls up and resumes at the end", () => {
    expect(followAfterScroll({ scrollTop: 100, clientHeight: 400, scrollHeight: 1000 })).toBe(false);
    expect(followAfterScroll({ scrollTop: 600, clientHeight: 400, scrollHeight: 1000 })).toBe(true);
  });
});

describe("log levels", () => {
  it("sorts levels into three tones; unknown ones are quiet", () => {
    expect(levelTone("ERROR")).toBe("severe");
    expect(levelTone("critical")).toBe("severe");
    expect(levelTone("WARNING")).toBe("warning");
    expect(levelTone("INFO")).toBe("quiet");
    expect(levelTone("TRACE")).toBe("quiet");
  });
});

describe("copy text", () => {
  it("puts a traceback right after its line", () => {
    const text = linesToText([
      { id: "1", ts: "t1", level: "INFO", source: "a", message: "one" },
      { id: "2", ts: "t2", level: "ERROR", source: "b", message: "two", detail: "Traceback\n  boom" },
    ]);
    expect(text).toBe("t1 INFO a one\nt2 ERROR b two\nTraceback\n  boom");
  });
});

describe("pause key", () => {
  it("is Space, alone", () => {
    expect(press()).toBe(true);
    expect(press({ key: "Enter" })).toBe(false);
    expect(press({ ctrlKey: true })).toBe(false);
    expect(press({ shiftKey: true })).toBe(false);
  });

  it("leaves Space to buttons, links and text boxes, and ignores key repeat", () => {
    expect(press({ targetUsesSpace: true })).toBe(false);
    expect(press({ repeat: true })).toBe(false);
    expect(press({ defaultPrevented: true })).toBe(false);
  });
});

describe("clock", () => {
  it("follows the interface language and survives bad input", () => {
    expect(formatClock(null, "en")).toBe("—");
    expect(formatClock("nope", "en")).toBe("nope");
    expect(formatClock("2026-11-03T14:32:05Z", "en")).toMatch(/\d/);
    expect(formatClock("2026-11-03T14:32:05Z", "xx-invalid-locale-tag-zzzzzzzzzz")).toMatch(/\d/);
  });
});

describe("log line ids and copy", () => {
  const rec = (ts: string, message: string) => ({ ts, level: "INFO", source: "app", message });

  it("keeps an id when the buffer rolls and the record moves up", () => {
    const a = withStableIds([rec("t1", "one"), rec("t2", "two")]);
    const b = withStableIds([rec("t2", "two"), rec("t3", "three")]);
    expect(b[0].id).toBe(a[1].id);
  });

  it("tells identical records apart", () => {
    const [x, y] = withStableIds([rec("t1", "same"), rec("t1", "same")]);
    expect(x.id).not.toBe(y.id);
  });

  it("copies the module with the line", () => {
    expect(linesToText([{ id: "1", ts: "t", level: "INFO", source: "app", module: "jobs", message: "m" }]))
      .toBe("t INFO app (jobs) m");
  });
});
