import { describe, expect, it } from "vitest";

import { agentDraftFrom } from "@/components/agent-llm-controls";
import { changedSections, emptyDraft } from "@/components/review-settings/model";

describe("changedSections for per-agent overrides", () => {
  const base = emptyDraft();
  const edited = { ...base, agentLLM: { security: { ...agentDraftFrom(null), model: "m" } } };

  it("counts them under Models at the workspace", () => {
    const c = changedSections(edited, base, "workspace");
    expect(c.get("models")).toBe(1);
    expect(c.has("categories")).toBe(false);
  });

  it("counts them under Categories at a repository", () => {
    const c = changedSections(edited, base, "repo");
    expect(c.get("categories")).toBe(1);
    expect(c.has("models")).toBe(false);
  });
});
