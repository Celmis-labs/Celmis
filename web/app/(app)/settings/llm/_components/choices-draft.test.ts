import { describe, expect, it } from "vitest";

import {
  blockingNote, changedRows, dirtyCards, profileDiff, profileProblem, saveCards,
  totalChanges, vectorStoreChanges, type CardReport, type ProfileFields, type ProfileScope,
} from "./choices-draft";

const saved: ProfileFields = {
  provider: "google", model: "gemini-pro", dims: "3072", baseUrl: "", localKey: "",
  fallbackModel: "", baseReasoning: "", engine: "api", language: "en",
  docsLanguage: "uk", docsEngine: "api",
};
const scope = (over: Partial<ProfileScope> = {}): ProfileScope => ({
  surface: "chat", embeddings: false, isLocal: false, profileVisible: true, editable: true, ...over,
});

describe("profileDiff", () => {
  it("is empty for an untouched draft", () => {
    expect(profileDiff(saved, { ...saved }, scope()).count).toBe(0);
  });

  it("counts a provider switch that clears the model as one change", () => {
    const d = profileDiff(saved, { ...saved, provider: "openai", model: "" }, scope());
    expect(d.selection).toBe(true);
    expect(d.count).toBe(1);
    expect(d.needsProfileCall).toBe(true);
  });

  it("puts documentation language in the same form, as its own change", () => {
    const d = profileDiff(saved, { ...saved, docsLanguage: "en" }, scope());
    expect(d.docsLanguage).toBe(true);
    expect(d.needsProfileCall).toBe(false);
    expect(d.count).toBe(1);
  });

  it("ignores fields the surface does not have", () => {
    const draft = { ...saved, docsLanguage: "en", fallbackModel: "x", language: "de", dims: "1" };
    expect(profileDiff(saved, draft, scope({ surface: "agent" })).count).toBe(0);
  });

  it("counts review fields on the review card only", () => {
    const draft = { ...saved, fallbackModel: "m2", baseReasoning: "high", language: "de", engine: "claude_code" };
    const d = profileDiff(saved, draft, scope({ surface: "review" }));
    expect(d).toMatchObject({ fallback: true, reasoning: true, language: true, engine: true });
    expect(d.count).toBe(4);
  });

  it("ignores profile edits while the profile form is hidden", () => {
    const d = profileDiff(saved, { ...saved, model: "other", docsEngine: "claude_code" },
      scope({ profileVisible: false }));
    expect(d.selection).toBe(false);
    expect(d.docsEngine).toBe(true);
  });

  it("is empty for a read-only viewer", () => {
    expect(profileDiff(saved, { ...saved, model: "x" }, scope({ editable: false })).count).toBe(0);
  });

  it("counts base URL and key only for a self-hosted server", () => {
    const draft = { ...saved, baseUrl: "http://x", localKey: "k" };
    expect(profileDiff(saved, draft, scope()).count).toBe(0);
    expect(profileDiff(saved, draft, scope({ isLocal: true })).count).toBe(2);
  });

  it("counts dimensions on embeddings", () => {
    expect(profileDiff(saved, { ...saved, dims: "1024" }, scope({ surface: "embeddings", embeddings: true })).dims).toBe(true);
  });
});

describe("profileProblem", () => {
  it("is null when nothing needs a profile call", () => {
    const d = profileDiff(saved, { ...saved, model: "" }, scope({ profileVisible: false }));
    expect(profileProblem({ ...saved, model: "" }, scope({ profileVisible: false }), d)).toBeNull();
  });

  it("asks for a model after a provider switch", () => {
    const draft = { ...saved, provider: "openai", model: "" };
    expect(profileProblem(draft, scope(), profileDiff(saved, draft, scope()))).toBe("model");
  });

  it("asks for a base URL on a self-hosted server", () => {
    const s = scope({ isLocal: true });
    const draft = { ...saved, provider: "openai_compatible", model: "llama" };
    expect(profileProblem(draft, s, profileDiff(saved, draft, s))).toBe("baseUrl");
  });

  it("refuses a fallback equal to the primary", () => {
    const s = scope({ surface: "review" });
    const draft = { ...saved, fallbackModel: "gemini-pro" };
    expect(profileProblem(draft, s, profileDiff(saved, draft, s))).toBe("fallback");
  });
});

describe("changedRows and vector store", () => {
  const base = { a: { model: "", maxOut: "" }, b: { model: "m", maxOut: "10" } };
  it("lists only the rows that differ", () => {
    expect(changedRows(["a", "b"] as const, base, { ...base, b: { model: "m", maxOut: "20" } })).toEqual(["b"]);
    expect(changedRows(["a", "b"] as const, base, { ...base, a: { model: " ", maxOut: "" } })).toEqual([]);
  });
  it("counts a picked type, a url and a key", () => {
    expect(vectorStoreChanges("local", "", { type: "", url: "", key: "" })).toBe(0);
    expect(vectorStoreChanges("local", "", { type: "local", url: "", key: "" })).toBe(0);
    expect(vectorStoreChanges("local", "", { type: "qdrant", url: "http://q", key: "k" })).toBe(3);
    // After a save the typed address is the new baseline.
    expect(vectorStoreChanges("qdrant", "http://q", { type: "qdrant", url: "http://q", key: "" })).toBe(0);
  });
});

describe("reports and saving", () => {
  const order = ["chat", "agent", "review"];
  const reports: Record<string, CardReport> = {
    chat: { title: "Chat", count: 2, valid: true },
    agent: { title: "Agent", count: 0, valid: false },
    review: { title: "Review", count: 1, valid: true },
  };
  it("totals and lists dirty cards in page order", () => {
    expect(totalChanges(reports)).toBe(3);
    expect(dirtyCards(order, reports)).toEqual(["chat", "review"]);
  });
  it("is blocked only by an invalid card that has changes", () => {
    expect(blockingNote(order, reports)).toBeNull();
    expect(blockingNote(order, { ...reports, review: { title: "Review", count: 1, valid: false, note: "Pick a model" } }))
      .toBe("Pick a model");
  });
  it("keeps saving the other cards when one fails", async () => {
    const calls: string[] = [];
    const round = await saveCards(order, reports, async (id) => {
      calls.push(id);
      if (id === "chat") throw new Error("422");
    });
    expect(calls).toEqual(["chat", "review"]);
    expect(round.saved).toEqual(["Review"]);
    expect(round.failed).toEqual([{ title: "Chat", message: "422" }]);
  });
});
