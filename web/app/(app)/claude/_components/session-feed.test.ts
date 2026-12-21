import { describe, expect, it } from "vitest";

import type { ActivityEntry } from "@/components/activity-log-logic";
import { applyFrame, endsOnQuestion, frameTime, type Frame } from "./session-feed";

const run = (frames: Frame[]): ActivityEntry[] => frames.reduce(applyFrame, [] as ActivityEntry[]);

describe("applyFrame", () => {
  it("turns each event kind into its entry", () => {
    const feed = run([
      { ev: "user", data: { text: "fix the 502" }, id: 1 },
      { ev: "text", data: { text: "Looking." }, id: 2 },
      { ev: "meta", data: { status: "starting_agent" }, id: 3 },
      { ev: "pushed", data: { branch: "fix/502" }, id: 4 },
      { ev: "error", data: { detail: "boom" }, id: 5 },
    ]);
    expect(feed.map((e) => e.kind)).toEqual(["user", "agent", "note", "note", "error"]);
    expect(feed[3]).toMatchObject({ text: "→ fix/502" });
    expect(feed[4]).toMatchObject({ text: "boom" });
  });

  it("answers a tool call with its result, oldest call first", () => {
    const feed = run([
      { ev: "tool_use", data: { name: "Read", input: "a.py" }, id: 1 },
      { ev: "tool_use", data: { name: "Run", input: "pytest" }, id: 2 },
      { ev: "tool_result", data: { preview: "file text", is_error: false }, id: 3 },
      { ev: "tool_result", data: { preview: "exit 1", is_error: true }, id: 4 },
    ]);
    expect(feed).toHaveLength(2);
    expect(feed[0]).toMatchObject({ name: "Read", result: "file text", failed: false });
    expect(feed[1]).toMatchObject({ name: "Run", result: "exit 1", failed: true });
  });

  it("keeps the whole input, not its first 200 characters", () => {
    const long = "x".repeat(900);
    const [e] = run([{ ev: "tool_use", data: { name: "Edit", input: long }, id: 1 }]);
    expect(e.kind === "tool" && e.input.length).toBe(900);
  });

  it("shows a failed result that has no call, and drops a fine one", () => {
    expect(run([{ ev: "tool_result", data: { preview: "denied", is_error: true }, id: 1 }])).toHaveLength(1);
    expect(run([{ ev: "tool_result", data: { preview: "ok", is_error: false }, id: 1 }])).toHaveLength(0);
  });

  it("ignores events it has no row for and does not change the list", () => {
    const before: ActivityEntry[] = [];
    expect(applyFrame(before, { ev: "result", data: {} })).toBe(before);
    expect(applyFrame(before, { ev: "meta", data: {} })).toBe(before);
    expect(applyFrame(before, { ev: "done", data: {} })).toBe(before);
  });

  it("names an entry by the server's event id", () => {
    const [e] = run([{ ev: "text", data: { text: "hi" }, id: 42 }]);
    expect(e.id).toBe("e42");
  });
});

describe("endsOnQuestion", () => {
  const agent = (text: string): ActivityEntry => ({ id: text, kind: "agent", text });
  it("is true when the last thing the agent said asks something", () => {
    expect(endsOnQuestion([agent("Which branch should I use?")])).toBe(true);
    expect(endsOnQuestion([agent("Done."), agent("Shall I add tests? ")])).toBe(true);
  });
  it("looks past tool calls and notes", () => {
    const tool: ActivityEntry = { id: "t", kind: "tool", name: "Read", input: "" };
    const note: ActivityEntry = { id: "n", kind: "note", text: "paused" };
    expect(endsOnQuestion([agent("Ready?"), tool, note])).toBe(true);
  });
  it("is false after a statement, a user turn, an error or nothing", () => {
    expect(endsOnQuestion([agent("All done.")])).toBe(false);
    expect(endsOnQuestion([agent("Ready?"), { id: "u", kind: "user", text: "yes" }])).toBe(false);
    expect(endsOnQuestion([{ id: "e", kind: "error", text: "?" }])).toBe(false);
    expect(endsOnQuestion([])).toBe(false);
  });
});

describe("frameTime", () => {
  it("leaves the first frame and frames that follow closely without a time", () => {
    expect(frameTime(undefined, 5000)).toBeUndefined();
    expect(frameTime(1000, 1200)).toBeUndefined();
    expect(frameTime(1000, 2400)).toBeUndefined();
  });
  it("stamps a frame that comes after a pause, however long the replay took", () => {
    expect(frameTime(1000, 3000)).toBe(3000);
    // A replay that has been going for a minute is still a replay.
    expect(frameTime(60_000, 60_300)).toBeUndefined();
  });
});
