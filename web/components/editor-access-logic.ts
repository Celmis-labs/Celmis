/**
 * The pure parts of Settings > Editor access: how a date is said, how the
 * person's tokens are told apart, and how a token's repositories are counted.
 * Kept out of the components so a test can run them without a DOM.
 */
import type { McpTokenRow } from "@/lib/api";

/** "20 Dec 2026" in the interface language; the ISO day if the language is unknown. */
export function formatDay(iso: string | null | undefined, locale: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  try {
    return new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(d);
  } catch {
    return iso.slice(0, 10);
  }
}

const MINUTE = 60;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** "2 min ago", "yesterday", "3 days ago"; past two weeks, the day itself.
 *  Never a hard-coded language: `Intl.RelativeTimeFormat` says it in the
 *  interface language. */
export function formatAgo(iso: string | null | undefined, locale: string, now: number = Date.now()): string {
  if (!iso) return "—";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return iso;
  const seconds = Math.round((then - now) / 1000);
  const abs = Math.abs(seconds);
  try {
    const rtf = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
    if (abs < MINUTE) return rtf.format(0, "second");
    if (abs < HOUR) return rtf.format(Math.round(seconds / MINUTE), "minute");
    if (abs < DAY) return rtf.format(Math.round(seconds / HOUR), "hour");
    if (abs < 14 * DAY) return rtf.format(Math.round(seconds / DAY), "day");
  } catch {
    // fall through to the day
  }
  return formatDay(iso, locale);
}

export type TokenState = "active" | "expired" | "revoked";

/** The API's status word as one of the three the page names. Anything that is
 *  not active or revoked is treated as expired: it cannot be used either way. */
export function tokenState(row: Pick<McpTokenRow, "status">): TokenState {
  if (row.status === "active") return "active";
  if (row.status === "revoked") return "revoked";
  return "expired";
}

/** Live tokens first, in the order they were given; the ended ones apart (the
 *  page folds them under "Expired (n)"). */
export function splitTokens<T extends Pick<McpTokenRow, "status">>(
  rows: readonly T[],
): { live: T[]; ended: T[] } {
  const live: T[] = [];
  const ended: T[] = [];
  for (const r of rows) (tokenState(r) === "active" ? live : ended).push(r);
  return { live, ended };
}

/** How many repositories a token reaches: what its patterns match now, or the
 *  patterns themselves when nothing matches yet. */
export function tokenRepoCount(row: Pick<McpTokenRow, "matched_repos" | "repos">): number {
  return row.matched_repos.length > 0 ? row.matched_repos.length : row.repos.length;
}

/** What names a token in a list: its label, else the last four of its id. */
export function tokenName(row: Pick<McpTokenRow, "label" | "id">): string {
  const label = row.label?.trim();
  return label ? label : `…${row.id.slice(-4)}`;
}
