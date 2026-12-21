import { describe, expect, it } from "vitest";

import {
  reviewLLMCalls, reviewLLMChangeCount, reviewLLMDiff, reviewLLMProblem, reviewModelString,
  type ReviewLLMDraft,
} from "@/components/review-settings/review-models";

const saved: ReviewLLMDraft = {
  provider: "google", model: "gemini-2.5-pro", baseUrl: "", localKey: "",
  fallbackModel: "", baseReasoning: "", engine: "api",
};
const edit = (p: Partial<ReviewLLMDraft>): ReviewLLMDraft => ({ ...saved, ...p });

describe("review LLM draft", () => {
  it("counts nothing when nothing changed, or when it cannot be edited", () => {
    expect(reviewLLMChangeCount(saved, saved)).toBe(0);
    expect(reviewLLMDiff(saved, edit({ model: "x" }), false).count).toBe(0);
    expect(reviewLLMDiff(null, saved).count).toBe(0);
    expect(reviewLLMDiff(saved, null).count).toBe(0);
  });

  it("counts a provider and model change once, and each other field once", () => {
    expect(reviewLLMChangeCount(saved, edit({ provider: "openai", model: "gpt-5" }))).toBe(1);
    expect(reviewLLMChangeCount(saved, edit({ fallbackModel: "gemini-2.5-flash", baseReasoning: "high" }))).toBe(2);
    expect(reviewLLMChangeCount(saved, edit({ engine: "claude_code" }))).toBe(1);
  });

  it("ignores the model form while the Claude Code engine is chosen", () => {
    const d = reviewLLMDiff(saved, edit({ engine: "claude_code", model: "other", fallbackModel: "f" }));
    expect(d.count).toBe(1);
    expect(d.engine).toBe(true);
    expect(d.needsProfileCall).toBe(false);
  });

  it("counts the base URL and key only for a self-hosted server, and no reasoning there", () => {
    const local = edit({ provider: "openai_compatible", model: "llama", baseUrl: "http://h/v1", localKey: "k" });
    const d = reviewLLMDiff(saved, local);
    expect(d.baseUrl && d.localKey && d.selection).toBe(true);
    expect(d.reasoning).toBe(false);
    expect(reviewLLMDiff(saved, edit({ baseUrl: "http://h", localKey: "k" })).count).toBe(0);
  });

  it("refuses a save that has no model, no self-hosted address, or a fallback equal to the model", () => {
    const diff = (d: ReviewLLMDraft) => reviewLLMDiff(saved, d);
    expect(reviewLLMProblem(edit({ provider: "openai", model: "" }), diff(edit({ provider: "openai", model: "" })))).toBe("model");
    const noUrl = edit({ provider: "openai_compatible", model: "llama" });
    expect(reviewLLMProblem(noUrl, diff(noUrl))).toBe("baseUrl");
    const same = edit({ fallbackModel: " gemini-2.5-pro " });
    expect(reviewLLMProblem(same, diff(same))).toBe("fallback");
    const ok = edit({ fallbackModel: "gemini-2.5-flash" });
    expect(reviewLLMProblem(ok, diff(ok))).toBeNull();
    expect(reviewLLMProblem(saved, diff(saved))).toBeNull();
  });

  it("makes the same calls the card made: profile first, then the engine", () => {
    const draft = edit({ model: "gemini-3", fallbackModel: " gemini-2.5-flash ", engine: "claude_code" });
    const calls = reviewLLMCalls(saved, draft, reviewLLMDiff(saved, draft));
    // Claude Code engine: the model form is hidden, so only the engine goes.
    expect(calls).toEqual([{ review_engine: "claude_code" }]);

    const both = edit({ model: "gemini-3", fallbackModel: " gemini-2.5-flash " });
    expect(reviewLLMCalls(saved, both, reviewLLMDiff(saved, both))).toEqual([{
      profiles: { review: { provider: "google", model: "gemini-3" } },
      review_fallback_model: "gemini-2.5-flash",
    }]);
  });

  it("sends the reasoning only when it changed, and the local key only when typed", () => {
    const withReasoning = edit({ baseReasoning: "high" });
    const [call] = reviewLLMCalls(saved, withReasoning, reviewLLMDiff(saved, withReasoning));
    expect(call.review_reasoning).toBe("high");
    const clear = { ...saved, baseReasoning: "low" };
    const cleared = { ...clear, baseReasoning: "" };
    expect(reviewLLMCalls(clear, cleared, reviewLLMDiff(clear, cleared))[0].review_reasoning).toBe("");
    const model = edit({ model: "m2" });
    expect("review_reasoning" in reviewLLMCalls(saved, model, reviewLLMDiff(saved, model))[0]).toBe(false);
    const local = edit({ provider: "openai_compatible", model: "llama", baseUrl: " http://h/v1 ", localKey: " k " });
    const [lc] = reviewLLMCalls(saved, local, reviewLLMDiff(saved, local));
    expect(lc.profiles?.review?.base_url).toBe("http://h/v1");
    expect(lc.provider_keys).toEqual({ openai_compatible: "k" });
    const noKey = edit({ provider: "openai_compatible", model: "llama", baseUrl: "http://h/v1" });
    expect(reviewLLMCalls(saved, noKey, reviewLLMDiff(saved, noKey))[0].provider_keys).toBeUndefined();
  });

  it("names the model the way the capability lookup is asked", () => {
    expect(reviewModelString({ provider: "google", model: "g" })).toBe("gemini/g");
    expect(reviewModelString({ provider: "litellm", model: "m" })).toBe("litellm_proxy/m");
    expect(reviewModelString({ provider: "openai_compatible", model: "m" })).toBe("openai/m");
    expect(reviewModelString({ provider: "openai", model: "m" })).toBe("openai/m");
    expect(reviewModelString({ provider: "openai", model: "" })).toBe("");
  });
});
