/**
 * Pure decisions of the pull-requests page: what the URL holds, what the
 * "Awaiting review" tile says, and which kind of result a row shows. No React,
 * so vitest can run it on its own.
 */

import type { PullRequestBucket } from "@/lib/api";

/** The page's filters as they sit in the URL (`?repo=…&state=open`).
 *  `number` is set by a link to one pull request (lib/pr-list-link.ts). */
export const PR_FILTER_SCHEMA = {
  q: {},
  repo: {},
  state: {},
  last: {},
  bucket: {},
  number: {},
} as const;

const BUCKETS: readonly PullRequestBucket[] = ["reviewed_today", "awaiting", "attention"];

/** An unknown `?bucket=` is ignored rather than sent to the server. */
export function toBucket(value: string): PullRequestBucket | "" {
  return (BUCKETS as readonly string[]).includes(value) ? (value as PullRequestBucket) : "";
}

/** `?number=` is one pull request's number: a whole number above zero, or
 *  no filter at all (never sent to the server as something it refuses). */
export function toPrNumber(value: string): number | null {
  if (!/^[1-9]\d*$/.test(value)) return null;
  const n = Number(value);
  return Number.isSafeInteger(n) ? n : null;
}

/**
 * The figure on a tile. "Awaiting review" is a lower bound when some
 * repository could not be listed in time: "≥3" is honest, "≥0" says nothing,
 * so a bound of zero shows a dash and the tile's note explains it.
 */
export function tileValue(
  count: number | undefined,
  opts: { partial?: boolean } = {},
): string {
  if (count === undefined || count === null) return "—";
  if (opts.partial && count === 0) return "—";
  return `${opts.partial ? "≥" : ""}${count}`;
}

export type LastReviewKind = "awaiting" | "none" | "result";

/** A row of the "Awaiting review" tile was never reviewed; a row with no
 *  result at all has nothing to show but a dash. */
export function lastReviewKind(status: string | null | undefined): LastReviewKind {
  if (status === "awaiting") return "awaiting";
  return status ? "result" : "none";
}

/** Only an open pull request can be paused, and not one that was never reviewed. */
export function canPause(pr: { state: string; last_review_status: string | null }): boolean {
  return pr.state === "open" && pr.last_review_status !== "awaiting";
}

/** `main ← feature/x`, with a dash for a side the provider did not report. */
export function branchLabel(base: string | null, head: string | null): string {
  if (!base && !head) return "—";
  return base ? `${base} ← ${head ?? "?"}` : (head ?? "—");
}

/** The id of the row next to `id` in `ids`, or null at the edge or when
 *  `id` is not there. */
export function neighbour(ids: readonly string[], id: string, step: 1 | -1): string | null {
  const at = ids.indexOf(id);
  if (at < 0) return null;
  return ids[at + step] ?? null;
}
