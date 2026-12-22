// Page-local: no shared component for this yet.
/**
 * How a session's own status words become the product's state words, and how
 * the list of sessions is narrowed. Pure, so both are tested
 * (`session-state.test.ts`) and the list and the session page agree.
 */

import type { RunStatus } from "@/components/ui/status";
import type { AgentSession } from "@/lib/api";

export type SessionStatus = AgentSession["status"];

export type SessionPill = { status: RunStatus; labelKey: string };

/**
 * The state pill of a session.
 *
 *   queued, running   Queued, Running (blue, never the action colour)
 *   paused            "Waiting for you" when the agent's last word was a
 *                     question, otherwise "Paused": no process is running and
 *                     a message carries the conversation on
 *   done              Passed (finished and pushed)
 *   error             Failed
 *   cancelled         Stopped
 */
export function sessionPill(status: SessionStatus, askedAQuestion = false): SessionPill {
  switch (status) {
    case "queued":
      return { status: "queued", labelKey: "runState.queued" };
    case "running":
      return { status: "running", labelKey: "runState.running" };
    case "paused":
      return askedAQuestion
        ? { status: "waiting", labelKey: "runState.waiting" }
        : { status: "deferred", labelKey: "claude.state.paused" };
    case "done":
      return { status: "success", labelKey: "runState.passed" };
    case "error":
      return { status: "failed", labelKey: "runState.failed" };
    default:
      return { status: "skipped", labelKey: "claude.state.stopped" };
  }
}

/** Is a process (or a queue slot) behind the session right now? */
export function isLive(status: SessionStatus | undefined): boolean {
  return status === "running" || status === "queued";
}

/** The state filter's values, in the order the menu lists them. A session
 *  that is queued counts as running there. */
export const STATE_FILTERS = ["running", "paused", "done", "error", "cancelled"] as const;

export function matchesState(status: SessionStatus, filter: string): boolean {
  if (!filter) return true;
  if (filter === "running") return isLive(status);
  return status === filter;
}

/** `owner/name` for a repository slug; the slug itself when the repository is
 *  not registered any more (a session outlives its repository). */
export function repoName(slug: string, names: ReadonlyMap<string, string>): string {
  return names.get(slug) ?? slug;
}

export type SessionFilters = {
  q: string;
  repo: string;
  state: string;
  /** "mine" keeps the signed-in person's sessions; anything else keeps all. */
  who: string;
  me: string | null;
};

/** The sessions that pass every filter, in their given order. */
export function filterSessions(
  sessions: readonly AgentSession[],
  f: SessionFilters,
  names: ReadonlyMap<string, string>,
): AgentSession[] {
  const q = f.q.trim().toLowerCase();
  return sessions.filter((s) => {
    if (f.repo && !(s.repo_slugs?.length ? s.repo_slugs : [s.repo_slug]).includes(f.repo)) return false;
    if (!matchesState(s.status, f.state)) return false;
    if (f.who === "mine" && f.me && s.created_by !== f.me) return false;
    if (q) {
      const hay = [s.title, s.prompt, repoName(s.repo_slug, names), s.created_by ?? ""].join("\n").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

/** Does the list hold anybody else's sessions? Only then is "Mine | Everyone's"
 *  worth offering: the API returns a member their own and an administrator
 *  everyone's. */
export function hasOthers(sessions: readonly AgentSession[], me: string | null): boolean {
  if (!me) return false;
  return sessions.some((s) => !!s.created_by && s.created_by !== me);
}

/** A time as a short relative phrase ("2 min. ago") in the interface
 *  language; the full date goes in the element's title. */
export function relativeTime(iso: string, locale: string, now: number = Date.now()): string {
  const at = new Date(iso).getTime();
  if (!iso || Number.isNaN(at)) return "";
  const seconds = Math.round((at - now) / 1000);
  const abs = Math.abs(seconds);
  const [value, unit]: [number, Intl.RelativeTimeFormatUnit] =
    abs < 60 ? [seconds, "second"]
      : abs < 3600 ? [Math.round(seconds / 60), "minute"]
        : abs < 86400 ? [Math.round(seconds / 3600), "hour"]
          : abs < 86400 * 30 ? [Math.round(seconds / 86400), "day"]
            : abs < 86400 * 365 ? [Math.round(seconds / (86400 * 30)), "month"]
              : [Math.round(seconds / (86400 * 365)), "year"];
  try {
    return new Intl.RelativeTimeFormat(locale, { numeric: "auto", style: "short" }).format(value, unit);
  } catch {
    return new Date(iso).toLocaleString();
  }
}

/** The full date and time, for a tooltip, in the interface language. */
export function absoluteTime(iso: string, locale: string): string {
  const d = new Date(iso);
  if (!iso || Number.isNaN(d.getTime())) return "";
  try {
    return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(d);
  } catch {
    return d.toLocaleString();
  }
}
