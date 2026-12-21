/**
 * The pure half of the Alerts page: which alerts a view shows, the counts on
 * the view switch, the choices of the Repository filter, the hand-off to a
 * session, and the example request in the instructions.
 *
 * Kept apart from the page so the rules can be tested without a browser.
 */

import type { IncomingAlert } from "@/lib/api";
import type { RunStatus, Severity } from "@/components/ui/status";

/** The view switch above the list. "all" shows every state. */
export type AlertView = "new" | "acked" | "fixed" | "all";
export const ALERT_VIEWS: readonly AlertView[] = ["new", "acked", "fixed", "all"];
export const DEFAULT_VIEW: AlertView = "new";

export function toView(value: string | null | undefined): AlertView {
  return (ALERT_VIEWS as readonly string[]).includes(value ?? "") ? (value as AlertView) : DEFAULT_VIEW;
}

/** The URL keys of the list's narrowing. `alert` is the open row. */
export const ALERT_FILTERS = {
  view: { default: DEFAULT_VIEW },
  q: {},
  severity: {},
  repo: {},
} as const;
export const OPEN_PARAM = "alert";

/** The server's severity words onto the shared `sev-*` scale. An unknown
 *  word is read as info, the quietest, rather than dropped. */
export function alertSeverity(word: string | null | undefined): Severity {
  return word === "critical" || word === "error" || word === "warning" ? word : "info";
}

/** The state of an alert onto the shared StatusPill scale: a new alert waits
 *  for a person, an acknowledged one is held, a fixed one is done. */
export const STATE_PILL: Record<IncomingAlert["status"], RunStatus> = {
  new: "waiting",
  acked: "queued",
  fixed: "success",
};

export type AlertFilter = {
  view: AlertView;
  /** Free text, matched against title, body, source and repository. */
  q: string;
  /** A severity word, or "" for all. */
  severity: string;
  /** A repository hint, NO_REPO for alerts without one, or "" for all. */
  repo: string;
};

/** The Repository filter's value for alerts that name no repository. */
export const NO_REPO = "-";

function matchesText(a: IncomingAlert, q: string): boolean {
  const needle = q.trim().toLowerCase();
  if (!needle) return true;
  return [a.title, a.body, a.source, a.repo_hint ?? ""].some((s) => s.toLowerCase().includes(needle));
}

/** Everything but the view switch: the counts on the switch follow these. */
export function narrow(alerts: readonly IncomingAlert[], f: Omit<AlertFilter, "view">): IncomingAlert[] {
  return alerts.filter((a) => {
    if (f.severity && alertSeverity(a.severity) !== f.severity) return false;
    if (f.repo === NO_REPO ? a.repo_hint : f.repo && a.repo_hint !== f.repo) return false;
    return matchesText(a, f.q);
  });
}

/** The rows of the list, newest first. */
export function visibleAlerts(alerts: readonly IncomingAlert[], f: AlertFilter): IncomingAlert[] {
  const rows = narrow(alerts, f).filter((a) => f.view === "all" || a.status === f.view);
  return rows.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
}

/** The number on each segment of the view switch, after the other filters. */
export function viewCounts(alerts: readonly IncomingAlert[], f: Omit<AlertFilter, "view">): Record<AlertView, number> {
  const rows = narrow(alerts, f);
  const out: Record<AlertView, number> = { new: 0, acked: 0, fixed: 0, all: rows.length };
  for (const a of rows) out[a.status] += 1;
  return out;
}

/** The repositories alerts named, sorted, for the Repository filter; whether
 *  any alert named none is returned separately so the page can word it. */
export function repoChoices(alerts: readonly IncomingAlert[]): { repos: string[]; hasNone: boolean } {
  const repos = new Set<string>();
  let hasNone = false;
  for (const a of alerts) {
    if (a.repo_hint) repos.add(a.repo_hint);
    else hasNone = true;
  }
  return { repos: [...repos].sort((a, b) => a.localeCompare(b)), hasNone };
}

/** True when anything but the view switch narrows the list. */
export function isNarrowed(f: Omit<AlertFilter, "view">): boolean {
  return !!(f.q.trim() || f.severity || f.repo);
}

/** The previous and next row around the open one, for the panel's arrows. */
export function neighbours<T extends { id: string }>(rows: readonly T[], id: string | null): { previous?: T; next?: T } {
  const i = id ? rows.findIndex((r) => r.id === id) : -1;
  if (i < 0) return {};
  return { previous: i > 0 ? rows[i - 1] : undefined, next: i < rows.length - 1 ? rows[i + 1] : undefined };
}

/** Where "Fix from here" goes: Start a session with the alert's text as the
 *  prompt, its repository pre-selected and the alert linked (`?prompt&repo&alert`). */
export function fixFromHereHref(a: Pick<IncomingAlert, "id" | "title" | "body" | "repo_hint">): string {
  const prompt = `Fix this production alert:\n\n${a.title}\n\n${a.body}`.slice(0, 4000);
  const q = new URLSearchParams({ prompt });
  if (a.repo_hint) q.set("repo", a.repo_hint);
  q.set("alert", a.id);
  return `/claude?${q.toString()}`;
}

/** The full ingest URL from the server's relative path. */
export function ingestUrl(origin: string, path: string | null | undefined): string | null {
  return path ? `${origin}/backend${path}` : null;
}

/** The example request of the plain-JSON instructions. `url` is the real
 *  ingest URL when the person has revealed it, else a placeholder. */
export function curlExample(url: string | null): string {
  return `curl -X POST ${url ?? "<ingest-url>"} \\
  -H 'Content-Type: application/json' \\
  -d '{
    "title": "Payment API 500s",
    "body": "rate > 5% on /api/pay",
    "severity": "critical",
    "repo": "owner/payments"
  }'`;
}

/** A moment in the interface's language ("21.12.26, 14:32" in Ukrainian),
 *  not the browser's: `formatDateTime` in lib/format reads navigator.language,
 *  which can differ from the language the person chose. "—" for nothing. */
export function formatWhen(iso: string | null | undefined, locale: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  try {
    return new Intl.DateTimeFormat(locale, { dateStyle: "short", timeStyle: "short" }).format(d);
  } catch {
    return new Intl.DateTimeFormat("en", { dateStyle: "short", timeStyle: "short" }).format(d);
  }
}

/** Where focus goes after Acknowledge or Mark fixed, whose buttons leave the
 *  footer when they succeed. `null` while the write is in flight.
 *    acknowledged  → "Mark fixed", the action that is left
 *    fixed         → the title at the top of the panel (no actions remain)
 *    unchanged     → back on the button that was pressed (the write failed) */
export function focusAfterAction(
  from: IncomingAlert["status"],
  now: IncomingAlert["status"],
  pending: boolean,
): "markFixed" | "title" | "pressed" | null {
  if (pending) return null;
  if (now === from) return "pressed";
  return now === "acked" ? "markFixed" : "title";
}
