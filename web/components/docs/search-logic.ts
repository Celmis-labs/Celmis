/**
 * The pure half of the Search page: the box that writes to the URL, the
 * scopes, the recent searches, the grouping of results. No imports, so vitest
 * runs it without a DOM.
 */

export type Scope = "code" | "docs" | "packs";
export const SCOPES: readonly Scope[] = ["code", "docs", "packs"];

/** A scope named in the URL, or the fallback when it is missing or unknown. */
export function parseScope(value: string | null | undefined, fallback: Scope = "code"): Scope {
  return (SCOPES as readonly string[]).includes(value ?? "") ? (value as Scope) : fallback;
}

/** The shortest text that is searched (the API refuses less). */
export const MIN_QUERY = 2;

/** The pause after the last key before the box's text is written to the URL. */
export const URL_WRITE_DELAY_MS = 250;

type Timers = {
  set: (fn: () => void, ms: number) => unknown;
  clear: (handle: unknown) => void;
};

/**
 * A text box whose value is also in the URL.
 *
 * Writing every key to the URL and reading the box back from it loses letters
 * when typing is fast: the URL answers late with an older value and overwrites
 * what was typed since. So the box keeps its own text. This writes it to the
 * URL after a pause (or at once on Enter), and decides whether a value that
 * arrives FROM the URL is an outside change (Back, "Clear all", a link) that
 * the box should show, or only the echo of something written here.
 *
 * Every write is remembered until its echo is seen. A URL value that matches
 * a remembered write is an echo (and drops that write and the older ones); any
 * other value is an outside change and is adopted, unless a write is still
 * waiting for its pause, in which case the person is typing and wins.
 */
export class TextToUrl {
  private handle: unknown = null;
  private waiting: string | null = null;
  private echoes: string[] = [];

  constructor(
    private readonly write: (value: string) => void,
    private readonly delay = URL_WRITE_DELAY_MS,
    private readonly timers: Timers = {
      set: (fn, ms) => setTimeout(fn, ms),
      clear: (h) => clearTimeout(h as ReturnType<typeof setTimeout>),
    },
  ) {}

  /** A write is waiting for the pause to end. */
  get pending(): boolean {
    return this.handle !== null;
  }

  /** The text changed: write it after the pause. */
  schedule(value: string): void {
    this.cancel();
    this.waiting = value;
    this.handle = this.timers.set(() => {
      this.handle = null;
      this.waiting = null;
      this.send(value);
    }, this.delay);
  }

  /** Write now (Enter, a pick from the recent list). */
  flush(value: string): void {
    this.cancel();
    this.send(value);
  }

  /** Forget the waiting write (the page is leaving). */
  cancel(): void {
    if (this.handle !== null) this.timers.clear(this.handle);
    this.handle = null;
    this.waiting = null;
  }

  /**
   * The URL now holds `urlValue` while the box shows `boxValue`. Returns the
   * text the box should switch to, or null to leave it alone.
   */
  observe(urlValue: string, boxValue: string): string | null {
    const at = this.echoes.indexOf(urlValue);
    if (at !== -1) {
      this.echoes.splice(0, at + 1);
      return null;
    }
    if (this.pending) return null;
    this.echoes = [];
    return urlValue === boxValue ? null : urlValue;
  }

  private send(value: string): void {
    this.echoes.push(value);
    if (this.echoes.length > 20) this.echoes.shift();
    this.write(value);
  }
}

export const RECENT_LIMIT = 5;
export const RECENT_STORAGE_KEY = "celmis.search.recent";

/** The searches kept in this browser: a list of strings, whatever was stored. */
export function parseRecent(raw: string | null | undefined): string[] {
  if (!raw) return [];
  try {
    const value: unknown = JSON.parse(raw);
    if (!Array.isArray(value)) return [];
    return value.filter((v): v is string => typeof v === "string" && v.trim().length >= MIN_QUERY).slice(0, RECENT_LIMIT);
  } catch {
    return [];
  }
}

/** The list after `query` was searched: newest first, no repeats (ignoring case), at most five. */
export function pushRecent(list: readonly string[], query: string): string[] {
  const q = query.trim();
  if (q.length < MIN_QUERY) return [...list];
  const key = q.toLowerCase();
  return [q, ...list.filter((x) => x.toLowerCase() !== key)].slice(0, RECENT_LIMIT);
}

/** Items in groups, groups in first-seen order. */
export function groupInOrder<T>(items: readonly T[], keyOf: (item: T) => string): { key: string; items: T[] }[] {
  const order: string[] = [];
  const by = new Map<string, T[]>();
  for (const item of items) {
    const key = keyOf(item);
    if (!by.has(key)) {
      by.set(key, []);
      order.push(key);
    }
    by.get(key)!.push(item);
  }
  return order.map((key) => ({ key, items: by.get(key)! }));
}

/** `path:line`, or just the path when there is no line. */
export function fileAndLine(file: string, line: number | null | undefined): string {
  return line && line > 0 ? `${file}:${line}` : file;
}

/** The query as it should reach the API, or "" when it is too short to search. */
export function searchableQuery(raw: string): string {
  const q = raw.trim();
  return q.length >= MIN_QUERY ? q : "";
}
