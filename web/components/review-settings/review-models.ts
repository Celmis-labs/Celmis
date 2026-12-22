/**
 * The review engine, review model, fallback and base reasoning, as the draft
 * of the Review settings page holds them — and the decisions about them, with
 * no React in it.
 *
 * They used to be one card on Models and providers, saved on their own. Now
 * they are part of the page's one draft: what counts as "changed", why a save
 * must wait, and which API calls a save makes are decided here and tested.
 * The calls themselves are made by the page.
 */

import type { LLMConfig, LLMConfigUpdate } from "@/lib/api";

/** The self-hosted (OpenAI-compatible) provider: base URL and key apply. */
export const SELF_HOSTED = "openai_compatible";

export type ReviewLLMDraft = {
  provider: string;
  model: string;
  /** Self-hosted server address. */
  baseUrl: string;
  /** Optional key for a self-hosted server; never read back from the server. */
  localKey: string;
  /** "" = no fallback. */
  fallbackModel: string;
  /** "" = none. A number is kept as its digits. */
  baseReasoning: string;
  engine: string;
};

export function reviewLLMFrom(config: LLMConfig): ReviewLLMDraft {
  const prof = config.profiles.review;
  return {
    provider: prof.provider,
    model: prof.model,
    baseUrl: prof.base_url ?? "",
    localKey: "",
    fallbackModel: config.review_fallback_model ?? "",
    baseReasoning: config.review_reasoning != null ? String(config.review_reasoning) : "",
    engine: config.review_engine ?? "api",
  };
}

export type ReviewLLMDiff = {
  /** Provider or model (picking a provider clears the model: one change). */
  selection: boolean;
  baseUrl: boolean;
  localKey: boolean;
  fallback: boolean;
  reasoning: boolean;
  engine: boolean;
  /** The profile call (model, fallback, reasoning, local key) is needed. */
  needsProfileCall: boolean;
  count: number;
};

const NONE: ReviewLLMDiff = {
  selection: false, baseUrl: false, localKey: false, fallback: false, reasoning: false,
  engine: false, needsProfileCall: false, count: 0,
};

export function isSelfHosted(d: Pick<ReviewLLMDraft, "provider">): boolean {
  return d.provider === SELF_HOSTED;
}

/** What differs between the saved review LLM settings and the draft. With the
 *  Claude Code engine chosen the model form is not on screen, so nothing it
 *  holds can change. Not editable: nothing counts. */
export function reviewLLMDiff(
  saved: ReviewLLMDraft | null, draft: ReviewLLMDraft | null, editable = true,
): ReviewLLMDiff {
  if (!saved || !draft || !editable) return NONE;
  const d = { ...NONE };
  const local = isSelfHosted(draft);
  if (draft.engine !== "claude_code") {
    d.selection = draft.provider !== saved.provider || draft.model !== saved.model;
    d.baseUrl = local && draft.baseUrl.trim() !== saved.baseUrl.trim();
    d.localKey = local && draft.localKey.trim() !== "";
    d.fallback = draft.fallbackModel.trim() !== saved.fallbackModel.trim();
    d.reasoning = !local && draft.baseReasoning.trim() !== saved.baseReasoning.trim();
  }
  d.engine = draft.engine !== saved.engine;
  d.needsProfileCall = d.selection || d.baseUrl || d.localKey || d.fallback || d.reasoning;
  d.count = [d.selection, d.baseUrl, d.localKey, d.fallback, d.reasoning, d.engine]
    .filter(Boolean).length;
  return d;
}

export function reviewLLMChangeCount(
  saved: ReviewLLMDraft | null, draft: ReviewLLMDraft | null,
): number {
  return reviewLLMDiff(saved, draft).count;
}

export type ReviewLLMProblem = "model" | "baseUrl" | "fallback" | null;

/** Why the profile call cannot be made yet. */
export function reviewLLMProblem(draft: ReviewLLMDraft | null, diff: ReviewLLMDiff): ReviewLLMProblem {
  if (!draft || !diff.needsProfileCall) return null;
  if (!draft.model) return "model";
  if (isSelfHosted(draft) && !draft.baseUrl.trim()) return "baseUrl";
  if (draft.fallbackModel.trim() !== "" && draft.fallbackModel.trim() === draft.model.trim()) {
    return "fallback";
  }
  return null;
}

/** The calls a save makes, in order — the same two the card made. The first
 *  carries the model, its fallback and the base reasoning together so the
 *  server can judge them as a pair; the reasoning is sent only when it
 *  changed, so an untouched value never turns a model change into a refusal
 *  about a level nobody edited. */
export function reviewLLMCalls(
  saved: ReviewLLMDraft, draft: ReviewLLMDraft, diff: ReviewLLMDiff,
): LLMConfigUpdate[] {
  const calls: LLMConfigUpdate[] = [];
  const local = isSelfHosted(draft);
  if (diff.needsProfileCall) {
    calls.push({
      profiles: {
        review: {
          provider: draft.provider,
          model: draft.model,
          ...(local ? { base_url: draft.baseUrl.trim() } : {}),
        },
      },
      review_fallback_model: draft.fallbackModel.trim(),
      ...(draft.baseReasoning.trim() !== saved.baseReasoning ? { review_reasoning: draft.baseReasoning.trim() } : {}),
      ...(local && draft.localKey.trim() ? { provider_keys: { [SELF_HOSTED]: draft.localKey.trim() } } : {}),
    });
  }
  if (diff.engine) calls.push({ review_engine: draft.engine } as LLMConfigUpdate);
  return calls;
}

/** The LiteLLM model string the capability lookups are asked about, from the
 *  draft — what the operator is looking at, saved or not. */
export function reviewModelString(d: Pick<ReviewLLMDraft, "provider" | "model">): string {
  if (!d.model) return "";
  if (d.provider === "litellm") return `litellm_proxy/${d.model}`;
  if (d.provider === "google") return `gemini/${d.model}`;
  if (d.provider === SELF_HOSTED) return `openai/${d.model}`;
  return `${d.provider}/${d.model}`;
}
