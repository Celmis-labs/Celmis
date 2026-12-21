/**
 * Pure decisions of the findings page: what the URL holds, which state
 * changes a finding offers, how the age and the footer figures read. No
 * React, so vitest can run it on its own.
 */

import type { IssueStatus } from "@/lib/api";

export const STATUSES: IssueStatus[] = ["open", "fixed", "dismissed", "resolved"];
export const SEVERITY_WORDS = ["critical", "error", "warning", "info"] as const;
export const CATEGORIES = [
  "bug", "security", "performance", "maintainability", "style", "other",
] as const;
export type SortKey = "newest" | "oldest" | "severity" | "last_seen";
export const SORTS: SortKey[] = ["newest", "oldest", "severity", "last_seen"];

/** The page's state in the URL. `status` defaults to "open": the question
 *  most visits ask. `status=` (empty) is the explicit "All". */
export const ISSUE_FILTER_SCHEMA = {
  q: {},
  status: { default: "open" },
  severity: {},
  category: {},
  repo: {},
  scope: {},
  resolution: {},
  outcome: {},
  repeats: {},
  sort: { default: "newest" },
} as const;

export function toStatus(v: string): "" | IssueStatus {
  return (STATUSES as string[]).includes(v) ? (v as IssueStatus) : "";
}

export function toScope(v: string): "" | "pr" | "backlog" {
  return v === "pr" || v === "backlog" ? v : "";
}

export function toSort(v: string): SortKey {
  return (SORTS as string[]).includes(v) ? (v as SortKey) : "newest";
}

/** The other states a finding can move to (never its own). */
export function statusTargets(current: IssueStatus): IssueStatus[] {
  return STATUSES.filter((s) => s !== current);
}

/** "3d", "5h", "12m": the age column, short on purpose. */
export function age(
  iso: string,
  now: number = Date.now(),
  format: (unit: "m" | "h" | "d", n: number) => string = (unit, n) => `${n}${unit}`,
): string {
  const ms = now - new Date(iso).getTime();
  if (!Number.isFinite(ms) || ms < 0) return "—";
  const m = Math.floor(ms / 60_000);
  if (m < 60) return format("m", m);
  const h = Math.floor(m / 60);
  if (h < 48) return format("h", h);
  return format("d", Math.floor(h / 24));
}

/** The last path segment, so a row reads `refunds.py:13`; the full path is
 *  the tooltip. */
export function fileLabel(path: string, line: number | null): string {
  const base = path.split("/").filter(Boolean).pop() ?? path;
  return line ? `${base}:${line}` : base;
}

/** The implementation rate as a percentage, or null while no suggestion of a
 *  merged pull request was decided (shown as a dash with a reason). */
export function ratePercent(rate: number | null | undefined): string | null {
  return rate === null || rate === undefined ? null : `${Math.round(rate * 100)}%`;
}

/** The repository column repeats one name on every row when the list is
 *  already narrowed to it; it shows only when it tells rows apart. */
export function showRepoColumn(repoFilter: string, repos: readonly string[]): boolean {
  if (repoFilter) return false;
  return new Set(repos.filter(Boolean)).size > 1;
}

/** How many of `ids` a bulk change would touch: those not already in `target`. */
export function bulkTargets<T extends { id: string; status: IssueStatus }>(
  rows: readonly T[], ids: readonly string[], target: IssueStatus,
): string[] {
  const pick = new Set(ids);
  return rows.filter((r) => pick.has(r.id) && r.status !== target).map((r) => r.id);
}
