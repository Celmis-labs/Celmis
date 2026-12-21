/**
 * Translation keys for the page's vocabularies. Kept apart from the logic so
 * that file stays free of wording.
 */

import type { SpendBucket } from "@/lib/api";

import type { FilterKey, Metric, RangePreset } from "./usage-logic";

export type Translate = (k: string, v?: Record<string, string | number>) => string;

export const FILTER_LABEL: Record<FilterKey, string> = {
  surface: "admin.usage.filterSurface",
  repo: "admin.usage.filterRepo",
  model: "admin.usage.filterModel",
  operation: "admin.usage.filterOperation",
  agent: "admin.usage.filterAgent",
};

export const BUCKET_LABEL: Record<SpendBucket, string> = {
  hour: "admin.usage.bucketHour",
  day: "admin.usage.bucketDay",
  week: "admin.usage.bucketWeek",
  month: "admin.usage.bucketMonth",
};

export const METRIC_LABEL: Record<Metric, string> = {
  cost: "admin.usage.metricCost",
  tokens: "admin.usage.metricTokens",
  calls: "admin.usage.metricCalls",
};

export function presetLabel(p: RangePreset, t: Translate): string {
  switch (p) {
    case "today": return t("admin.usage.rangeToday");
    case "d7": return t("admin.usage.rangeDays", { days: 7 });
    case "d30": return t("admin.usage.rangeDays", { days: 30 });
    case "d90": return t("admin.usage.rangeDays", { days: 90 });
    case "month": return t("admin.usage.rangeMonth");
    default: return t("admin.usage.rangeCustom");
  }
}

/**
 * The surface strings are internal, and two of them read as the same thing
 * in a list: `automation` is the Celmis planner turning a sentence into a
 * plan, `agent` is a Claude Code session. A key NOT in this map still
 * renders, under its raw string: a surface added on the backend has to show
 * up as a number somebody can ask about, not vanish from the page.
 */
const SURFACE_LABEL: Record<string, { label: string; hint: string }> = {
  qa: { label: "admin.usage.surfaceQa", hint: "admin.usage.surfaceQaHint" },
  automation: { label: "admin.usage.surfaceAutomation", hint: "admin.usage.surfaceAutomationHint" },
  review: { label: "admin.usage.surfaceReview", hint: "admin.usage.surfaceReviewHint" },
  vault: { label: "admin.usage.surfaceVault", hint: "admin.usage.surfaceVaultHint" },
  agent: { label: "admin.usage.surfaceAgent", hint: "admin.usage.surfaceAgentHint" },
  deps: { label: "admin.usage.surfaceDeps", hint: "admin.usage.surfaceDepsHint" },
  rules_generate: { label: "admin.usage.surfaceRulesGenerate", hint: "admin.usage.surfaceRulesGenerateHint" },
  issue_resolve: { label: "admin.usage.surfaceIssueResolve", hint: "admin.usage.surfaceIssueResolveHint" },
  learning: { label: "admin.usage.surfaceLearning", hint: "admin.usage.surfaceLearningHint" },
  pr_chat: { label: "admin.usage.surfacePrChat", hint: "admin.usage.surfacePrChatHint" },
  embeddings: { label: "admin.usage.surfaceEmbeddings", hint: "admin.usage.surfaceEmbeddingsHint" },
  other: { label: "admin.usage.surfaceOther", hint: "admin.usage.surfaceOtherHint" },
};

const BILLING_LABEL: Record<string, string> = {
  subscription: "admin.usage.billingSubscription",
  api_key: "admin.usage.billingApiKey",
};

/** Label only: for the filter chip, where the hint has no room. */
export function surfaceLabel(key: string, t: Translate): string {
  const known = SURFACE_LABEL[key];
  return known ? t(known.label) : key;
}

export type RowMeta = { label: string; hint?: string };

/** Label and one line of what the surface is. An unknown key keeps its raw
 *  string and has nothing to explain. */
export function surfaceRow(key: string, t: Translate): RowMeta {
  const known = SURFACE_LABEL[key];
  return known ? { label: t(known.label), hint: t(known.hint) } : { label: key };
}

export function billingRow(key: string, t: Translate): RowMeta {
  return { label: BILLING_LABEL[key] ? t(BILLING_LABEL[key]) : key };
}
