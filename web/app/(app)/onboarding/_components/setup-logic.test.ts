import { describe, expect, it } from "vitest";

import {
  CHANGE_HREF, SETUP_STEPS, countDone, firstOpenStep, newlyDone, providerSummary,
} from "./setup-logic";

describe("setup steps", () => {
  it("are the seven, each with a settings page to change it on", () => {
    expect(SETUP_STEPS).toHaveLength(7);
    for (const id of SETUP_STEPS) expect(CHANGE_HREF[id]).toMatch(/^\//);
  });
  it("the open step is the first one not done", () => {
    expect(firstOpenStep([true, true, false, false, false, false, false])).toBe("git");
    expect(firstOpenStep([true, true, true, true, true, true, true])).toBeNull();
    expect(firstOpenStep([false, true, true, true, true, true, true])).toBe("workspace");
  });
  it("counts what is done", () => {
    expect(countDone([true, false, true])).toBe(2);
  });
});

describe("newlyDone", () => {
  const none = [false, false, false, false, false, false, false];
  it("says nothing on the first look", () => {
    expect(newlyDone(null, [true, ...none.slice(1)])).toBeNull();
  });
  it("names the step that was completed since the last look", () => {
    expect(newlyDone(none, [true, false, false, false, false, false, false])).toBe("workspace");
    expect(newlyDone([true, false, false, false, false, false, false],
      [true, true, false, false, false, false, false])).toBe("llm");
  });
  it("says nothing when nothing changed or a step went back", () => {
    expect(newlyDone([true, ...none.slice(1)], [true, ...none.slice(1)])).toBeNull();
    expect(newlyDone([true, ...none.slice(1)], none)).toBeNull();
  });
});

describe("providerSummary", () => {
  it("lists the connected providers by name and never a key", () => {
    const keys = [
      { provider: "google", connected: true },
      { provider: "openai", connected: false },
      { provider: "anthropic", connected: true },
    ];
    expect(providerSummary(keys, (p) => p.toUpperCase())).toBe("GOOGLE, ANTHROPIC");
  });
});

import { decodeJob, encodeJob, jobPhase } from "./setup-logic";

describe("background jobs started from Setup", () => {
  const mark = { startedAt: 1000, baseline: "old error" };
  it("survive a round trip through storage", () => {
    expect(decodeJob(encodeJob(mark))).toEqual(mark);
    expect(decodeJob(null)).toBeNull();
    expect(decodeJob("junk|x")).toBeNull();
  });
  it("run until a new error appears or the limit passes", () => {
    expect(jobPhase(null, 2000, 5000, null)).toBe("idle");
    expect(jobPhase(mark, 2000, 5000, "old error")).toBe("running");
    expect(jobPhase(mark, 2000, 5000, "new error")).toBe("idle");
    expect(jobPhase(mark, 7000, 5000, "old error")).toBe("stalled");
  });
});
