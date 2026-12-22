/**
 * ActivityLog: the pure half. What an entry is, how a run of entries folds
 * into blocks, when the reader counts as "at the end", and how a time is
 * written in the interface language.
 *
 * Nothing here touches the DOM or React, so it is tested on its own
 * (`activity-log-logic.test.ts`).
 */

type Stamp = {
  /** When the browser received it (ms since the epoch). Absent for entries
   *  replayed from the stored log: the server does not send a time with an
   *  event, and a replay would otherwise show the moment the page opened. */
  at?: number;
};

export type ToolEntry = Stamp & {
  id: string;
  kind: "tool";
  name: string;
  /** What the tool was called with, as the server sent it. */
  input: string;
  /** What came back. Absent until the result arrives. */
  result?: string;
  failed?: boolean;
};

export type ActivityEntry =
  | (Stamp & { id: string; kind: "user" | "agent" | "note" | "error"; text: string })
  | ToolEntry;

export type ActivityBlock =
  | { type: "entry"; id: string; entry: Exclude<ActivityEntry, ToolEntry>; separated: boolean }
  | { type: "tools"; id: string; tools: ToolEntry[] };

/** A run of this many tool calls or more folds under one line. */
export const FOLD_AT = 4;

/** Entries drawn at first; "Show earlier" reveals this many more each press. */
export const WINDOW = 400;

/** The reader is "at the end" within this many pixels of it (today's rule). */
export const END_THRESHOLD = 80;

export function isNearEnd(
  m: { scrollHeight: number; scrollTop: number; clientHeight: number },
  threshold = END_THRESHOLD,
): boolean {
  return m.scrollHeight - m.scrollTop - m.clientHeight < threshold;
}

/**
 * Entries into blocks: a user message opens a new turn (drawn with a rule
 * above it, except the first block), and consecutive tool calls become one
 * block so a long run can fold.
 */
export function groupEntries(entries: readonly ActivityEntry[]): ActivityBlock[] {
  const blocks: ActivityBlock[] = [];
  for (const entry of entries) {
    if (entry.kind === "tool") {
      const last = blocks[blocks.length - 1];
      if (last && last.type === "tools") last.tools.push(entry);
      else blocks.push({ type: "tools", id: `tools:${entry.id}`, tools: [entry] });
    } else {
      blocks.push({ type: "entry", id: entry.id, entry, separated: entry.kind === "user" && blocks.length > 0 });
    }
  }
  return blocks;
}

/**
 * Is a run of tool calls open? An explicit choice by the reader wins. Without
 * one: a short run is open, a run holding a failure is open (it is the thing
 * to read), and the run still growing at the end of the log is open, so it
 * does not fold shut under somebody watching it.
 */
export function toolRunOpen(
  tools: readonly ToolEntry[],
  isLast: boolean,
  choice: boolean | undefined,
): boolean {
  if (choice !== undefined) return choice;
  if (tools.length < FOLD_AT) return true;
  return isLast || tools.some((t) => t.failed);
}

/** "Read, Edit, Run +2": the distinct tool names of a run, three at most. */
export function toolNames(tools: readonly ToolEntry[], max = 3): string {
  const seen: string[] = [];
  for (const t of tools) if (!seen.includes(t.name)) seen.push(t.name);
  const shown = seen.slice(0, max).join(", ");
  return seen.length > max ? `${shown} +${seen.length - max}` : shown;
}

/** The first non-empty line of a tool's input, for the collapsed row. */
export function firstLine(text: string): string {
  for (const line of text.split("\n")) {
    const s = line.trim();
    if (s) return s;
  }
  return "";
}

/** How many entries of `total` to draw when `limit` is the window. */
export function windowStart(total: number, limit: number): number {
  return Math.max(0, total - limit);
}

/**
 * A time in the interface language: clock time when it is today, date and
 * time when it is not. `locale` is the app's language code ("uk", "en").
 */
export function formatEntryTime(at: number | undefined, locale: string, now: number = Date.now()): string {
  if (at === undefined || !Number.isFinite(at)) return "";
  const d = new Date(at);
  const n = new Date(now);
  const sameDay =
    d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate();
  try {
    return new Intl.DateTimeFormat(
      locale,
      sameDay ? { timeStyle: "medium" } : { dateStyle: "short", timeStyle: "short" },
    ).format(d);
  } catch {
    return d.toLocaleTimeString();
  }
}
