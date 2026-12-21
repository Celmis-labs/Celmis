/**
 * What the Overview decides from the review history, as pure functions.
 */

import type { ReviewRunOut } from "@/lib/api";
import type { RunStatus } from "@/components/ui/status";

/** The two reasons a run needs a person: it failed, or it asks for changes. */
export type WaitingKind = "failed" | "changes";

const isFailed = (r: ReviewRunOut) => r.status === "failed" || r.status === "error";
const isChanges = (r: ReviewRunOut) =>
  r.verdict === "changes" || r.verdict === "request_changes";

export function waitingKind(r: ReviewRunOut): WaitingKind | null {
  if (isFailed(r)) return "failed";
  // A partial run lost agents: the verdict it shows was reached without them.
  if (r.status === "partial" && (r.agents_failed ?? []).length > 0) return "failed";
  if (isChanges(r) && r.status !== "queued" && r.status !== "running") return "changes";
  return null;
}

/** Runs that need a person, newest first, one per pull request (the latest
 *  run of a pull request is the one that matters). `runs` is newest first. */
export function pickWaitingRuns(
  runs: readonly ReviewRunOut[],
  max = 5,
): { run: ReviewRunOut; kind: WaitingKind }[] {
  const seen = new Set<string>();
  const out: { run: ReviewRunOut; kind: WaitingKind }[] = [];
  for (const run of runs) {
    const key = run.pr_ref || run.id;
    if (seen.has(key)) continue;
    seen.add(key);
    const kind = waitingKind(run);
    if (kind) out.push({ run, kind });
    if (out.length >= max) break;
  }
  return out;
}

/** How many runs started in the last `days` days. */
export function runsWithinDays(runs: readonly ReviewRunOut[], days: number, now: number): number {
  const from = now - days * 86_400_000;
  return runs.filter((r) => {
    const at = Date.parse(r.started_at);
    return Number.isFinite(at) && at >= from;
  }).length;
}

/** "owner/repo" and the number out of a run, from its fields or its
 *  `provider:owner/repo#n` reference. */
export function prParts(r: Pick<ReviewRunOut, "pr_ref" | "pr_repo" | "pr_number">): {
  repo: string; number: number | null;
} {
  if (r.pr_repo && r.pr_number != null) return { repo: r.pr_repo, number: r.pr_number };
  const m = /^(?:[^:]+:)?(.+?)#(\d+)$/.exec(r.pr_ref ?? "");
  if (m) return { repo: m[1], number: Number(m[2]) };
  return { repo: r.pr_ref ?? "", number: null };
}

/** A run's one word: the lifecycle when it is not finished or went wrong, the
 *  verdict when it is. `label` is a message key. */
export function runPill(r: ReviewRunOut): { status: RunStatus; label: string } {
  const s = r.status === "error" ? "failed" : r.status;
  if (s === "failed") return { status: "failed", label: "runState.failed" };
  if (s === "queued") return { status: "queued", label: "runState.queued" };
  if (s === "running") return { status: "running", label: "runState.running" };
  if (s === "deferred") return { status: "deferred", label: "runState.deferred" };
  if (s === "skipped" || r.verdict === "skipped") return { status: "skipped", label: "runState.skipped" };
  if (isChanges(r)) return { status: "waiting", label: "dashboard.verdict.changes" };
  if (r.verdict === "approve") return { status: "success", label: "dashboard.verdict.approve" };
  if (r.verdict === "comment") return { status: "skipped", label: "dashboard.verdict.comment" };
  return { status: "skipped", label: "dashboard.verdict.other" };
}

/** The first line of a run's summary, cut to a glance. */
export function summaryLine(summary: string | null | undefined, max = 110): string {
  const line = (summary ?? "").replace(/[#*_`>]/g, "").split("\n").map((l) => l.trim()).find(Boolean) ?? "";
  return line.length > max ? `${line.slice(0, max - 1).trimEnd()}…` : line;
}
