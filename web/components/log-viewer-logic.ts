/**
 * The rules of the log viewer, kept free of React so node can test them.
 */

export type LogLine = {
  /** Stable within one list; not shown. */
  id: string;
  /** ISO time. */
  ts: string;
  /** DEBUG, INFO, WARNING, ERROR, CRITICAL (anything else is shown as it is). */
  level: string;
  /** The logger or module that wrote the line. */
  source: string;
  /** The module, when the server says which; copied with the line. */
  module?: string;
  message: string;
  /** A traceback or other lines that belong under the message. */
  detail?: string;
};

/** How close to the bottom still counts as "at the end", in pixels: a
 *  fractional scroll position and a scrollbar rounding must not unpin it. */
export const AT_END_SLACK_PX = 24;

export type ScrollMetrics = { scrollTop: number; clientHeight: number; scrollHeight: number };

/** Is the view scrolled to the end of the lines? Content that does not
 *  overflow is at its end. */
export function isAtEnd(m: ScrollMetrics, slack: number = AT_END_SLACK_PX): boolean {
  return m.scrollHeight - m.scrollTop - m.clientHeight <= slack;
}

/** The viewer follows new lines exactly while the person is at the end: any
 *  scroll that leaves the end stops following, scrolling back to it resumes. */
export function followAfterScroll(m: ScrollMetrics): boolean {
  return isAtEnd(m);
}

export type LevelTone = "severe" | "warning" | "quiet";

export function levelTone(level: string): LevelTone {
  switch (level.toUpperCase()) {
    case "CRITICAL":
    case "ERROR":
      return "severe";
    case "WARNING":
    case "WARN":
      return "warning";
    default:
      return "quiet";
  }
}

/** "14:32:05": the time of day of a line, in the interface language. Input
 *  that is not a date is shown as it came; nothing gives a dash. */
export function formatClock(iso: string | null | undefined, locale: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const opts: Intl.DateTimeFormatOptions = { hour: "2-digit", minute: "2-digit", second: "2-digit" };
  try {
    return new Intl.DateTimeFormat(locale, opts).format(d);
  } catch {
    return new Intl.DateTimeFormat(undefined, opts).format(d);
  }
}

/** The lines as plain text for the clipboard, one record per line, a
 *  traceback after its record. */
export function linesToText(lines: readonly LogLine[]): string {
  return lines
    .map((l) => `${l.ts} ${l.level} ${l.source}${l.module ? ` (${l.module})` : ""} ${l.message}` + (l.detail ? `\n${l.detail}` : ""))
    .join("\n");
}

/** The key that pauses and resumes a stream. Space, with nothing held down,
 *  and only when the focus is not on something that uses Space itself. */
export function isPauseKey(e: {
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  defaultPrevented: boolean;
  repeat: boolean;
  targetUsesSpace: boolean;
}): boolean {
  if (e.key !== " " || e.defaultPrevented || e.repeat) return false;
  if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return false;
  return !e.targetUsesSpace;
}

function hashText(text: string): string {
  let h = 5381;
  for (let i = 0; i < text.length; i++) h = ((h * 33) ^ text.charCodeAt(i)) >>> 0;
  return h.toString(36);
}

/** Gives each record an id that stays the same when the buffer rolls: time,
 *  logger and a hash of the message, plus a count for identical records. */
export function withStableIds(records: readonly Omit<LogLine, "id">[]): LogLine[] {
  const seen = new Map<string, number>();
  return records.map((r) => {
    const base = `${r.ts}|${r.source}|${hashText(r.message)}`;
    const n = seen.get(base) ?? 0;
    seen.set(base, n + 1);
    return { ...r, id: n ? `${base}#${n}` : base };
  });
}
