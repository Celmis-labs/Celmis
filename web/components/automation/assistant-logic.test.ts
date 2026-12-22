import { describe, expect, it } from "vitest";

import { anchorAfterAsk, assistantStatus } from "./assistant-logic";
import {
  looksLikeNoProvider, planState, providerCallout, providerProblem, saysItItself, stepState,
} from "./plan-card-logic";

describe("assistantStatus", () => {
  it("is empty for an empty thread", () => {
    expect(assistantStatus(undefined, false)).toBe("");
  });
  it("says reading, then plan ready, and stays quiet once the plan is cancelled", () => {
    expect(assistantStatus({ id: "a", status: "reading" }, false)).toBe("automation.assistant.thinking");
    expect(assistantStatus({ id: "a", status: "planned" }, false)).toBe("automation.assistant.planReady");
    expect(assistantStatus({ id: "a", status: "planned" }, true)).toBe("");
  });
  it("announces the end of every turn", () => {
    expect(assistantStatus({ id: "a", status: "answered" }, false)).toBe("automation.assistant.statusAnswered");
    expect(assistantStatus({ id: "a", status: "failed" }, false)).toBe("automation.assistant.statusFailed");
    expect(assistantStatus({ id: "a", status: "stopped" }, false)).toBe("automation.assistant.statusStopped");
    expect(assistantStatus({ id: "a", status: "started" }, false)).toBe("automation.assistant.statusStarted");
  });
  it("calls a plan that cannot be run an answer, not a plan to review", () => {
    expect(assistantStatus({ id: "a", status: "planned" }, false, false)).toBe("automation.assistant.statusAnswered");
  });
  it("gives the same key for the same state, so a poll does not re-announce it", () => {
    const turn = { id: "a", status: "answered" };
    expect(assistantStatus(turn, false)).toBe(assistantStatus({ ...turn }, false));
  });
  it("says nothing for a status it does not know", () => {
    expect(assistantStatus({ id: "a", status: "queued" }, false)).toBe("");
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

describe("stepState", () => {
  it("shows steps only for a pressed plan", () => {
    expect(stepState("planned", 0, undefined)).toBeNull();
    expect(stepState("started", 0, undefined)).toBe("queued");
  });
  it("marks reported steps queued or failed and the next one running", () => {
    const done = [{ action: "a", result: {} }, { action: "b", result: { error: "boom" } }];
    expect(stepState("started", 0, done)).toBe("queued");
    expect(stepState("started", 1, done)).toBe("failed");
    expect(stepState("started", 2, done)).toBe("running");
  });
});

describe("looksLikeNoProvider wording from the server", () => {
  it("matches the planner's own phrase", () => {
    expect(looksLikeNoProvider("Could not read that: no API key is configured")).toBe(true);
  });
});

describe("providerProblem", () => {
  it("knows a missing key by the server's code, whatever the text says", () => {
    expect(providerProblem({
      error: "Could not read that: no 'gemini' key is set up for this workspace.",
      result: { error_code: "no_api_key" },
    })).toBe("noKey");
    expect(providerProblem({ error: "Не вдалося", result: { error_code: "no_api_key" } })).toBe("noKey");
  });
  it("falls back to the wording, then to nothing", () => {
    expect(providerProblem({ error: "Could not read that: no API key is configured", result: {} }))
      .toBe("noProvider");
    expect(providerProblem({ error: "Could not read that: timeout", result: { error_code: "local_timeout" } }))
      .toBeNull();
    expect(providerProblem({ error: null })).toBeNull();
  });
});

describe("providerProblem for a key that is saved and cannot be read", () => {
  it("is its own problem, not a missing key", () => {
    expect(providerProblem({
      error: "Could not read that: credentials corrupted for provider='gemini'.",
      result: { error_code: "key_unreadable" },
    })).toBe("keyUnreadable");
  });
  it("hides the server's sentence for both coded problems, not for the guessed one", () => {
    expect(saysItItself("noKey")).toBe(true);
    expect(saysItItself("keyUnreadable")).toBe(true);
    expect(saysItItself("noProvider")).toBe(false);
    expect(saysItItself(null)).toBe(false);
  });
});

describe("providerCallout", () => {
  it("tells an owner or admin to add the key and links to Models and providers", () => {
    expect(providerCallout("noKey", true)).toEqual({ messages: ["automation.assistant.noKey"], link: true });
    expect(providerCallout("keyUnreadable", true))
      .toEqual({ messages: ["automation.assistant.keyUnreadable"], link: true });
    expect(providerCallout("noProvider", true))
      .toEqual({ messages: ["automation.assistant.noProvider"], link: true });
  });
  it("tells anybody else to ask a workspace administrator, with no link to a locked page", () => {
    expect(providerCallout("noKey", false))
      .toEqual({ messages: ["automation.assistant.noKeyAskAdmin"], link: false });
    expect(providerCallout("keyUnreadable", false))
      .toEqual({ messages: ["automation.assistant.keyUnreadableAskAdmin"], link: false });
    expect(providerCallout("noProvider", false))
      .toEqual({ messages: ["automation.assistant.noProvider", "projects.ask.askAdmin"], link: false });
  });
  it("reads a role still loading as one that cannot save keys", () => {
    expect(providerCallout("noKey", undefined)).toEqual(providerCallout("noKey", false));
  });
});
