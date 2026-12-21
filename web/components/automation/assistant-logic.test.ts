import { describe, expect, it } from "vitest";

import { anchorAfterAsk, assistantStatus } from "./assistant-logic";
import { looksLikeNoProvider, planState } from "./plan-card-logic";

describe("assistantStatus", () => {
  it("is empty for an empty thread and a finished answer", () => {
    expect(assistantStatus(undefined, false)).toBe("");
    expect(assistantStatus({ id: "a", status: "answered" }, false)).toBe("");
  });
  it("says reading, then plan ready, and stays quiet once the plan is cancelled", () => {
    expect(assistantStatus({ id: "a", status: "reading" }, false)).toBe("automation.assistant.thinking");
    expect(assistantStatus({ id: "a", status: "planned" }, false)).toBe("automation.assistant.planReady");
    expect(assistantStatus({ id: "a", status: "planned" }, true)).toBe("");
  });
});

describe("anchorAfterAsk", () => {
  const thread = [{ id: "1", status: "answered" }, { id: "2", status: "reading" }];
  it("anchors nothing for a thread that was only opened", () => {
    expect(anchorAfterAsk(null, "s", thread)).toBeNull();
  });
  it("anchors the new question once its turn is in the thread", () => {
    expect(anchorAfterAsk({ sid: "s", count: 1 }, "s", thread)).toBe("2-q");
    expect(anchorAfterAsk({ sid: "s", count: 2 }, "s", thread)).toBeNull();
  });
  it("forgets a question asked in another chat", () => {
    expect(anchorAfterAsk({ sid: "other", count: 0 }, "s", thread)).toBeNull();
  });
});

describe("planState", () => {
  it("maps the server words onto the shared scale", () => {
    expect(planState("planned", false)).toBe("waiting");
    expect(planState("reading", false)).toBe("running");
    expect(planState("started", false)).toBe("queued");
    expect(planState("stopped", false)).toBe("skipped");
    expect(planState("answered", false)).toBeNull();
    expect(planState("answered", true)).toBe("failed");
  });
});

describe("looksLikeNoProvider", () => {
  it("recognises a missing key or provider and nothing else", () => {
    expect(looksLikeNoProvider("Could not read that: No API key configured")).toBe(true);
    expect(looksLikeNoProvider("Could not read that: timeout")).toBe(false);
    expect(looksLikeNoProvider(null)).toBe(false);
  });
});
