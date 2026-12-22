import { describe, expect, it } from "vitest";

import {
  FOLD_AT, firstLine, formatEntryTime, groupEntries, isNearEnd, toolNames, toolRunOpen, windowStart,
  type ActivityEntry, type ToolEntry,
} from "./activity-log-logic";

const tool = (id: string, name = "Read", extra: Partial<ToolEntry> = {}): ToolEntry => ({
  id, kind: "tool", name, input: "x", ...extra,
});

describe("isNearEnd", () => {
  it("is true within 80px of the end and false past it", () => {
    expect(isNearEnd({ scrollHeight: 1000, scrollTop: 530, clientHeight: 400 })).toBe(true);
    expect(isNearEnd({ scrollHeight: 1000, scrollTop: 500, clientHeight: 400 })).toBe(false);
  });
  it("is true for a log that does not scroll", () => {
    expect(isNearEnd({ scrollHeight: 300, scrollTop: 0, clientHeight: 300 })).toBe(true);
  });
});

describe("groupEntries", () => {
  it("joins consecutive tool calls and separates a later user turn", () => {
    const entries: ActivityEntry[] = [
      { id: "1", kind: "user", text: "fix it" },
      { id: "2", kind: "agent", text: "looking" },
      tool("3"), tool("4", "Edit"),
      { id: "5", kind: "agent", text: "done" },
      { id: "6", kind: "user", text: "and tests?" },
    ];
    const blocks = groupEntries(entries);
    expect(blocks.map((b) => b.type)).toEqual(["entry", "entry", "tools", "entry", "entry"]);
    const tools = blocks[2];
    expect(tools.type === "tools" && tools.tools.map((t) => t.id)).toEqual(["3", "4"]);
    // The first user message opens the log; the second opens a turn.
    expect(blocks[0].type === "entry" && blocks[0].separated).toBe(false);
    expect(blocks[4].type === "entry" && blocks[4].separated).toBe(true);
  });
  it("is empty for no entries", () => {
    expect(groupEntries([])).toEqual([]);
  });
});

describe("toolRunOpen", () => {
  const run = (n: number, failedAt = -1) =>
    Array.from({ length: n }, (_, i) => tool(String(i), "Read", { failed: i === failedAt }));
  it("keeps a short run open", () => {
    expect(toolRunOpen(run(FOLD_AT - 1), false, undefined)).toBe(true);
  });
  it("folds a long finished run", () => {
    expect(toolRunOpen(run(FOLD_AT), false, undefined)).toBe(false);
  });
  it("keeps a long run open when it is the one still growing or holds a failure", () => {
    expect(toolRunOpen(run(FOLD_AT), true, undefined)).toBe(true);
    expect(toolRunOpen(run(FOLD_AT, 1), false, undefined)).toBe(true);
  });
  it("obeys the reader's own choice either way", () => {
    expect(toolRunOpen(run(FOLD_AT), false, true)).toBe(true);
    expect(toolRunOpen(run(1), true, false)).toBe(false);
  });
});

describe("toolNames and firstLine", () => {
  it("lists distinct names and counts the rest", () => {
    const t = ["Read", "Edit", "Read", "Run", "Grep", "Glob"].map((n, i) => tool(String(i), n));
    expect(toolNames(t)).toBe("Read, Edit, Run +2");
    expect(toolNames(t.slice(0, 2))).toBe("Read, Edit");
  });
  it("takes the first line that has text", () => {
    expect(firstLine("\n  \n  pytest -q  \nmore")).toBe("pytest -q");
    expect(firstLine("")).toBe("");
  });
});

describe("windowStart", () => {
  it("never goes below zero", () => {
    expect(windowStart(10, 400)).toBe(0);
    expect(windowStart(1000, 400)).toBe(600);
  });
});

describe("formatEntryTime", () => {
  const now = new Date(2026, 11, 21, 15, 0, 0).getTime();
  it("is empty without a time", () => {
    expect(formatEntryTime(undefined, "en", now)).toBe("");
  });
  it("writes today's time without a date", () => {
    const at = new Date(2026, 11, 21, 12, 4, 11).getTime();
    expect(formatEntryTime(at, "en", now)).toMatch(/12:04:11/);
  });
  it("adds the date for another day, in the interface language", () => {
    const at = new Date(2026, 11, 19, 9, 30, 0).getTime();
    const en = formatEntryTime(at, "en", now);
    const uk = formatEntryTime(at, "uk", now);
    expect(en).toMatch(/12\/19\/26|19\/12\/2026|12\/19\/2026/);
    expect(uk).toMatch(/19\.12\.26|19\.12\.2026/);
  });
  it("falls back for a locale the runtime rejects", () => {
    const at = new Date(2026, 11, 21, 12, 4, 11).getTime();
    expect(formatEntryTime(at, "not a locale!!", now)).not.toBe("");
  });
});
