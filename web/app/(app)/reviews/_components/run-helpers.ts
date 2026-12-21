/**
 * What the Runs pages decide about a run, as plain functions: which words a
 * run's state and verdict get, which pull request it belongs to, what it hid.
 * No React here, so the decisions can be read and tested on their own.
 */

import type { OpenPull, ReviewRunOut } from "@/lib/api";
import type { Severity } from "@/components/ui/status";

/** How many findings a run hid before posting — 0 for a run that predates
 *  the record, which gets no count rather than a false "nothing hidden". */
export function hiddenTotal(run: Pick<ReviewRunOut, "hidden"> | null | undefined): number {
  const h = run?.hidden;
  if (!h || typeof h !== "object") return 0;
  const n = (v: unknown) => (typeof v === "number" && Number.isFinite(v) && v > 0 ? v : 0);
  const byRule = Object.values(h.by_rule ?? {}).reduce((a, v) => a + n(v), 0);
  return byRule + n(h.duplicates) + n(h.near_duplicates) + n(h.low_confidence)
    + n(h.no_evidence) + n(h.coverage_claim) + n(h.veto) + n(h.learned);
}

/** The tooltip: what was hidden and why, rule by rule. The count alone is
 *  the claim this surface exists to stop making — "dropped 7" with no
 *  WHAT is how a filter eats true positives unnoticed. */
export function hiddenHint(
  run: Pick<ReviewRunOut, "hidden">,
  t: (key: string, params?: Record<string, string | number>) => string,
): string {
  const h = run.hidden ?? {};
  const rules = Object.entries(h.by_rule ?? {})
    .filter(([, v]) => typeof v === "number" && v > 0)
    .map(([rule, v]) => `${rule} ×${v}`)
    .join(", ") || "—";
  const base = t("reviews.hiddenHint", {
    rules,
    duplicates: h.duplicates ?? 0,
    near: h.near_duplicates ?? 0,
    low: h.low_confidence ?? 0,
    evidence: h.no_evidence ?? 0,
    coverage: h.coverage_claim ?? 0,
    veto: h.veto ?? 0,
  });
  // The learned filter: what it left out, or in report-only mode what it would.
  const learned = (h.learned ?? 0) > 0 ? t("reviews.hiddenLearned", { count: h.learned ?? 0 }) : "";
  const would = (h.learned_would_hide ?? 0) > 0
    ? t("reviews.hiddenLearnedWould", {
      count: h.learned_would_hide ?? 0,
      titles: (h.learned_items ?? []).map((i) => i.title).slice(0, 5).join("; ") || "—",
    })
    : "";
  return `${base}${learned}${would}`;
}

/** The lifecycle word of a run. 'error' is what the queue's except-arm
 *  writes; it is the same claim as 'failed'. */
export function runState(run: Pick<ReviewRunOut, "status" | "verdict">): string {
  const s = run.status === "error" ? "failed" : (run.status ?? "");
  if (s) return s;
  // A row that predates `status` carries the lifecycle word in `verdict`.
  const v = run.verdict ?? "";
  return ["queued", "deferred", "running", "failed", "skipped", "partial", "complete"].includes(v)
    ? v : "complete";
}

export const ACTIVE_STATES = new Set(["queued", "deferred", "running"]);

/** Legacy skips carry verdict='skipped' with status='complete'. */
export function isSkipped(run: Pick<ReviewRunOut, "status" | "verdict">): boolean {
  return runState(run) === "skipped" || run.verdict === "skipped";
}

/** The message key of a verdict, or null when the run has none to give: a
 *  review that did not run (queued, running, failed, skipped) has no verdict,
 *  and the serialiser folds its status into the field. */
export function verdictKey(run: Pick<ReviewRunOut, "status" | "verdict">): string | null {
  const state = runState(run);
  if (state !== "complete" && state !== "partial") return null;
  switch (run.verdict) {
    case "approve":
      return "reviews.verdict.approve";
    case "comment":
      return "reviews.verdict.comment";
    case "changes":
    case "request_changes":
      return "reviews.verdict.changes";
    default:
      return null;
  }
}

/** Which pull request a run belongs to. The run's own columns win; a row
 *  that predates them is read from the reference (`github:owner/repo#42`,
 *  or a pull request URL). */
export type RunPr = {
  provider: string | null;
  repo: string | null;
  number: number | null;
};

export function runPr(
  run: Pick<ReviewRunOut, "pr_ref" | "pr_provider" | "pr_repo" | "pr_number">,
): RunPr {
  if (run.pr_repo && run.pr_number) {
    return { provider: run.pr_provider ?? null, repo: run.pr_repo, number: run.pr_number };
  }
  const ref = run.pr_ref ?? "";
  const short = ref.match(/^([a-z]+):(.+?)#(\d+)$/i);
  if (short) return { provider: short[1].toLowerCase(), repo: short[2], number: Number(short[3]) };
  const url = ref.match(/^https?:\/\/[^/]+\/(.+?)\/(?:-\/)?(?:pull|pulls|merge_requests|pull-requests)\/(\d+)/i);
  if (url) return { provider: run.pr_provider ?? null, repo: url[1], number: Number(url[2]) };
  return { provider: run.pr_provider ?? null, repo: run.pr_repo ?? null, number: run.pr_number ?? null };
}

/** `sandbox#6` — the repository's last segment and the number. */
export function shortRef(pr: RunPr, fallback: string): string {
  if (!pr.repo || !pr.number) return fallback;
  const name = pr.repo.split("/").pop() || pr.repo;
  return `${name}#${pr.number}`;
}

export function prKey(repo: string | null | undefined, number: number | null | undefined): string {
  return `${(repo ?? "").toLowerCase()}#${number ?? ""}`;
}

/** Where the list's filters are remembered for the run page's Back link. */
export const LIST_KEY = "celmis.reviews.list";

export function runHref(id: string): string {
  return `/reviews/${encodeURIComponent(id)}`;
}

export function severityCounts(
  run: Pick<ReviewRunOut, "critical" | "error" | "warning" | "info">,
): Partial<Record<Severity, number>> {
  return {
    critical: run.critical ?? 0,
    error: run.error ?? 0,
    warning: run.warning ?? 0,
    info: run.info ?? 0,
  };
}

/** Where the pull request lives on its host, when it can be told. The list of
 *  reviewed pull requests knows the real URL (self-hosted included); without
 *  it only GitHub's is certain. */
export function hostUrl(pr: RunPr, known?: { url: string | null } | null): string | null {
  if (known?.url) return known.url;
  if (pr.provider === "github" && pr.repo && pr.number) {
    return `https://github.com/${pr.repo}/pull/${pr.number}`;
  }
  return null;
}

/** Shorthand ref the backend parses for every provider.
 *
 * `_parse_pr_ref` only recognises *URLs* on the vendor-hosted domains
 * (github.com / gitlab.com / bitbucket.org), while `provider:owner/repo#N`
 * works for self-hosted instances too — so we send the shorthand and keep
 * `pr.url` purely as a "open the PR" link. Same construction as the PR list
 * on the Repositories page. */
export function prRefOf(pr: OpenPull): string {
  return `${pr.provider}:${pr.repo}#${pr.number}`;
}

/** Stable client-side identity for a finding.
 *
 * Findings live inside a JSON blob and get reordered between re-runs, so an
 * array index is useless as a key. We derive one from the fields that actually
 * pin a finding down. The API stores whatever key we send and returns it back,
 * so self-consistency here is what matters — it does not need to equal the
 * server-side `finding_key()` helper. */
export function findingKey(
  f: { rule_id?: string; file_path: string; line: number; title: string },
): string {
  const basis = `${f.rule_id || ""}|${f.file_path}|${f.line}|${f.title.trim().slice(0, 120)}`;
  return btoa(unescape(encodeURIComponent(basis))).replace(/[^a-zA-Z0-9]/g, "").slice(0, 20);
}

/** What a closing dialog or sheet does with focus: hand it back to the element
 *  that opened it. Radix does this itself for a Trigger it rendered; these
 *  dialogs are opened from state, so no Trigger exists and focus fell to
 *  <body>. A trigger that is gone (a menu item that unmounted) is left alone,
 *  so the library's own fallback still applies. */
export function restoreFocus(
  target: { isConnected: boolean; focus: () => void } | null | undefined,
): (e: { preventDefault: () => void }) => void {
  return (e) => {
    if (!target || !target.isConnected) return;
    e.preventDefault();
    target.focus();
  };
}

/** What the Findings tab says when a run has none: a finished run found
 *  nothing, a failed or skipped one never looked, and one still going will
 *  show them when it is done. Returns an i18n key. */
export function noFindingsKey(state: string): string {
  if (state === "complete" || state === "partial") return "reviews.noFindings";
  if (state === "failed") return "reviews.run.noFindingsFailed";
  if (state === "skipped") return "reviews.run.noFindingsSkipped";
  return "reviews.run.noFindingsYet";
}

/** A pasted reference the server can read: `provider:owner/repo#NUM`, or a
 *  link to a pull request or merge request (a self-hosted GitLab included).
 *  Checked before sending, so a typo is answered in the dialog instead of
 *  being queued as a run that fails. The server stays the judge. */
export function looksLikePrRef(ref: string): boolean {
  const s = ref.trim();
  if (/^(github|gitlab|bitbucket):[\w./-]+#\d+$/.test(s)) return true;
  return /^https?:\/\/[^\s/]+\/\S*\/(pull|merge_requests|pull-requests)\/\d+(?:[/?#]\S*)?$/.test(s);
}
