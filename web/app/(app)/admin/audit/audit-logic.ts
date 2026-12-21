/**
 * Pure helpers of the audit log page: the "Since" presets, the record-type
 * segments and how each maps onto the API's filters, cell text that leaves an
 * empty cell empty, the scan that pages a filter the API cannot apply, and the
 * CSV filter that keeps an export equal to the list on screen.
 *
 * No React, no fetch: everything here is tested in `audit-logic.test.ts`.
 */

import type { AuditRecord } from "@/lib/api";

/** The record as /api/audit returns it. `lib/api.ts` types the model-call
 *  fields only; the rest are on the dataclass (src/security/audit.py) and
 *  come back for every record that has them. All optional, so an older
 *  backend still type-checks; `workspace_id: null` is a real answer ("this
 *  belongs to no workspace"), not a missing one. */
export type FullAuditRecord = AuditRecord & {
  workspace_id?: string | null;
  actor?: string | null;
  actor_id?: string | null;
  ip?: string | null;
  target?: string | null;
  question_hash?: string | null;
  response_hash?: string | null;
  files_sent?: string[] | null;
  redaction?: Record<string, unknown> | null;
  extra?: Record<string, unknown> | null;
};

/** `mode` of a record written by `record_action` (src/security/audit.py). */
export const ACTION_MODE = "action";

// ─── Since ──────────────────────────────────────────────────────────────

export const SINCE_PRESETS = ["24h", "7d", "30d"] as const;
export type SincePreset = (typeof SINCE_PRESETS)[number];
/** "" is any time. */
export type Since = "" | SincePreset | "custom";

const PRESET_MS: Record<SincePreset, number> = {
  "24h": 24 * 3600_000,
  "7d": 7 * 24 * 3600_000,
  "30d": 30 * 24 * 3600_000,
};

const CALENDAR_DAY = /^\d{4}-\d{2}-\d{2}$/;

/** An instant in the form the log writes (`datetime.now(UTC).isoformat()`),
 *  to the second: the API compares timestamps as strings. */
export function toUtcIso(d: Date): string {
  return d.toISOString().replace(/\.\d{3}Z$/, "+00:00");
}

/** The `from_ts` filter for a "Since" choice, or undefined for none. A custom
 *  day is sent as the day ("2026-12-01"), which sorts before every instant of
 *  that day; a custom choice with no valid day yet filters nothing. */
export function sinceToFromTs(since: Since, customDay: string, now: Date): string | undefined {
  if (since === "") return undefined;
  if (since === "custom") {
    if (!CALENDAR_DAY.test(customDay)) return undefined;
    return Number.isNaN(new Date(customDay).getTime()) ? undefined : customDay;
  }
  return toUtcIso(new Date(now.getTime() - PRESET_MS[since]));
}

// ─── Segments ───────────────────────────────────────────────────────────

export const SEGMENTS = ["all", "model", "actions", "errors"] as const;
export type Segment = (typeof SEGMENTS)[number];

export type RecordPredicate = (r: { mode?: string | null; error?: string | null }) => boolean;

const isModelCall: RecordPredicate = (r) => (r.mode ?? "") !== ACTION_MODE;
const hasError: RecordPredicate = (r) => Boolean(r.error);

/** How a segment (and, under "Model calls", one chosen mode) maps onto the
 *  API. `mode` goes to the server; `predicate` is what the server cannot
 *  express ("every mode but action", "has an error") and is applied here. */
export function segmentQuery(segment: Segment, modelMode: string): { mode?: string; predicate?: RecordPredicate } {
  switch (segment) {
    case "actions":
      return { mode: ACTION_MODE };
    case "model":
      return modelMode ? { mode: modelMode } : { predicate: isModelCall };
    case "errors":
      return { predicate: hasError };
    default:
      return {};
  }
}

/** Modes of model calls: every mode in the facets except the action mode. */
export function modelModes(modes: readonly string[]): string[] {
  return modes.filter((m) => m && m !== ACTION_MODE);
}

export type AuditStats = {
  total_calls: number;
  input_tokens: number;
  output_tokens: number;
  errors: number;
};

export type Totals = { records: number; tokensIn?: number; tokensOut?: number };

/** Totals of the current view, from the stats the page has:
 *  `base` for every mode, `actions` for the action mode, `mode` for the one
 *  chosen model mode. Undefined until the stats it needs have arrived. Errors
 *  have a count and no token totals (the API does not sum them). */
export function segmentTotals(
  segment: Segment,
  modelMode: string,
  stats: { base?: AuditStats; actions?: AuditStats; mode?: AuditStats },
): Totals | undefined {
  const of = (s?: AuditStats): Totals | undefined =>
    s && { records: s.total_calls, tokensIn: s.input_tokens, tokensOut: s.output_tokens };
  switch (segment) {
    case "all":
      return of(stats.base);
    case "actions":
      return of(stats.actions);
    case "model":
      if (modelMode) return of(stats.mode);
      if (!stats.base || !stats.actions) return undefined;
      return {
        records: Math.max(0, stats.base.total_calls - stats.actions.total_calls),
        tokensIn: Math.max(0, stats.base.input_tokens - stats.actions.input_tokens),
        tokensOut: Math.max(0, stats.base.output_tokens - stats.actions.output_tokens),
      };
    case "errors":
      return stats.base && { records: stats.base.errors };
  }
}

/** The number on each segment, from the same stats. */
export function segmentCounts(stats: { base?: AuditStats; actions?: AuditStats }): Partial<Record<Segment, number>> {
  const { base, actions } = stats;
  return {
    all: base?.total_calls,
    model: base && actions ? Math.max(0, base.total_calls - actions.total_calls) : undefined,
    actions: actions?.total_calls,
    errors: base?.errors,
  };
}

// ─── Paging ─────────────────────────────────────────────────────────────

export type ScanResult<T> = {
  rows: T[];
  /** Server offset where the next page starts. */
  nextOffset: number;
  /** The server may hold more records after `nextOffset`. */
  more: boolean;
  /** Records read from the server for this page. */
  read: number;
};

/**
 * One page of records, starting at server offset `start`.
 *
 * Without a predicate this is the server's own page. With one, records are
 * read in chunks and kept when they match, until the page is full, the log
 * ends, `remaining` matches have been found (the known total says there are
 * no more, so the scan does not read on to the end of the log), or
 * `maxChunks` chunks have been read (a page of a rare match must not turn
 * into a read of the whole log). `nextOffset` says where the next page picks
 * up, right after the last record this one looked at.
 *
 * Chunks are requested at multiples of `chunkSize`, one after another (the
 * API rate-limits bursts), so the same chunk always has the same offset and
 * a cache in front of `fetchChunk` serves a page that starts mid-chunk, or a
 * page visited again, without a request.
 */
export async function scanPage<T>(
  fetchChunk: (offset: number, limit: number) => Promise<T[]>,
  opts: {
    start: number;
    pageSize: number;
    predicate?: (r: T) => boolean;
    /** Matches known to exist from `start` on (a total minus the rows of
     *  the earlier pages). */
    remaining?: number;
    chunkSize?: number;
    maxChunks?: number;
  },
): Promise<ScanResult<T>> {
  const { start, pageSize, predicate, remaining, chunkSize = 1000, maxChunks = 10 } = opts;
  if (!predicate) {
    const recs = await fetchChunk(start, pageSize);
    return { rows: recs, nextOffset: start + recs.length, more: recs.length === pageSize, read: recs.length };
  }
  const want = remaining == null ? pageSize : Math.max(0, Math.min(pageSize, remaining));
  if (want === 0) return { rows: [], nextOffset: start, more: false, read: 0 };
  const rows: T[] = [];
  let chunkStart = Math.floor(start / chunkSize) * chunkSize;
  for (let n = 0; n < maxChunks; n++) {
    const recs = await fetchChunk(chunkStart, chunkSize);
    for (let i = Math.max(0, start - chunkStart); i < recs.length; i++) {
      if (!predicate(recs[i])) continue;
      rows.push(recs[i]);
      if (rows.length === want) {
        const nextOffset = chunkStart + i + 1;
        const more = remaining != null
          ? remaining > want
          : i + 1 < recs.length || recs.length === chunkSize;
        return { rows, nextOffset, more, read: nextOffset - start };
      }
    }
    const end = chunkStart + recs.length;
    if (recs.length < chunkSize) {
      const nextOffset = Math.max(start, end);
      return { rows, nextOffset, more: false, read: nextOffset - start };
    }
    chunkStart = end;
  }
  return { rows, nextOffset: chunkStart, more: true, read: chunkStart - start };
}

/** The footer of the current page: "from–to of total", and whether there is
 *  a next one. Never an impossible range: at the end of the log the total is
 *  the rows counted, and otherwise it is at least the last row shown (the
 *  stats may be older than the page: the log keeps growing). `before` is how
 *  many rows the earlier pages showed (a scanned page can hold fewer than a
 *  full page). */
export function pageRange(before: number, shown: number, total: number | undefined, more: boolean) {
  const from = shown === 0 ? 0 : before + 1;
  const to = before + shown;
  // Past the total while the log says there is more, the total is older than
  // the page: no number is right, so none is shown ("501–550") until the stats
  // catch up. "of 550" with Next still active would contradict itself.
  const stale = more && total != null && to > total;
  const shownTotal = !more ? to : stale ? undefined : total;
  // Exactly at the total is the end; past it, the scan's "there is more" is
  // the better answer.
  const hasNext = more && (total == null || to !== total);
  return { from, to, total: shownTotal, hasNext, stale };
}

/** Same filter, other page: the part of the list's query key that names the
 *  filter (everything but the trailing offset) is equal. Only then may the
 *  rows on screen stay while the next page loads. */
export function sameFilterKey(a: readonly unknown[] | undefined, b: readonly unknown[]): boolean {
  if (!a || a.length !== b.length) return false;
  return JSON.stringify(a.slice(0, -1)) === JSON.stringify(b.slice(0, -1));
}

/** A small cache of chunks in insertion order: the oldest goes first once
 *  there are `max`, and an entry older than `maxAgeMs` is a miss (the log
 *  grows; a chunk read minutes ago no longer sits at its offset). Keyed by
 *  the caller (filter, offset, limit). */
export class ChunkCache<T> {
  private map = new Map<string, { value: T[]; at: number }>();
  constructor(private max = 40, private maxAgeMs = 60_000, private now: () => number = Date.now) {}
  get(key: string): T[] | undefined {
    const hit = this.map.get(key);
    if (!hit) return undefined;
    if (this.now() - hit.at > this.maxAgeMs) {
      this.map.delete(key);
      return undefined;
    }
    return hit.value;
  }
  set(key: string, value: T[]): void {
    this.map.delete(key);
    this.map.set(key, { value, at: this.now() });
    while (this.map.size > this.max) {
      const oldest = this.map.keys().next().value as string;
      this.map.delete(oldest);
    }
  }
  get size(): number {
    return this.map.size;
  }
}

// ─── Cells ──────────────────────────────────────────────────────────────

/** 950, 1.2k, 48k, 3.4M: the tokens column, where the width is the point. */
export function compactNumber(n: number): string {
  const abs = Math.abs(n);
  const fmt = (v: number) => (v >= 100 ? String(Math.round(v)) : String(Math.round(v * 10) / 10));
  if (abs < 1000) return String(Math.round(n));
  if (abs < 1_000_000) return `${n < 0 ? "-" : ""}${fmt(abs / 1000)}k`;
  return `${n < 0 ? "-" : ""}${fmt(abs / 1_000_000)}M`;
}

/** "1.2k → 300", or "" when the record carries no tokens (an action). */
export function formatTokens(input: number | null | undefined, output: number | null | undefined): string {
  const i = input ?? 0;
  const o = output ?? 0;
  if (i <= 0 && o <= 0) return "";
  return `${compactNumber(i)} → ${compactNumber(o)}`;
}

/** "850 ms", "4.1 s", "2 min 5 s", or "" when nothing was timed. */
export function formatDuration(ms: number | null | undefined): string {
  if (!ms || ms <= 0) return "";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${Math.round(ms / 100) / 10} s`;
  const m = Math.floor(ms / 60_000);
  const s = Math.round((ms % 60_000) / 1000);
  return s ? `${m} min ${s} s` : `${m} min`;
}

/** Who did it and what it was about, from fields the record has: the person,
 *  then the repository. Empty when it has neither. */
export function whoWhat(r: { actor?: string | null; repo?: string | null }): string {
  return [r.actor, r.repo].filter((v): v is string => Boolean(v)).join(" · ");
}

/** Time of a record: the time with seconds when it is today, the short date
 *  and the time otherwise. The full timestamp is in the side panel. */
export function formatWhen(iso: string, now: Date, locale?: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const sameDay = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  try {
    return sameDay
      ? d.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit", second: "2-digit" })
      : d.toLocaleString(locale, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  } catch {
    return d.toLocaleString();
  }
}

/** Operation facets as Select options, grouped by the part before the first
 *  dot ("review", "auth", "codebase"); an operation with no dot is ungrouped. */
export function operationOptions(ops: readonly string[]): Array<{ value: string; label: string; group?: string }> {
  return [...ops]
    .sort((a, b) => a.localeCompare(b))
    .map((op) => {
      const dot = op.indexOf(".");
      return dot > 0 ? { value: op, label: op, group: op.slice(0, dot) } : { value: op, label: op };
    });
}

/** Entries of a dict field (redaction counts, extra) as "key: value" text,
 *  values that are not strings written as JSON. Empty dicts give none. */
export function dictEntries(d: Record<string, unknown> | null | undefined): Array<[string, string]> {
  if (!d || typeof d !== "object") return [];
  return Object.entries(d)
    .filter(([, v]) => v !== undefined && v !== null && v !== "")
    .map(([k, v]) => [k, typeof v === "string" ? v : JSON.stringify(v)]);
}

// ─── CSV ────────────────────────────────────────────────────────────────

/** Split CSV text into records, quoted fields (commas, quotes, line breaks
 *  inside) kept whole. Each record is returned as its raw text and its
 *  parsed fields, so a filtered file is the original lines, byte for byte. */
export function splitCsv(text: string): Array<{ raw: string; fields: string[] }> {
  const out: Array<{ raw: string; fields: string[] }> = [];
  let fields: string[] = [];
  let field = "";
  let quoted = false;
  let startAt = 0;
  const endRecord = (end: number) => {
    fields.push(field);
    out.push({ raw: text.slice(startAt, end), fields });
    fields = [];
    field = "";
  };
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"') {
        if (text[i + 1] === '"') {
          field += '"';
          i++;
        } else quoted = false;
      } else field += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") {
      fields.push(field);
      field = "";
    } else if (c === "\r" || c === "\n") {
      endRecord(i);
      if (c === "\r" && text[i + 1] === "\n") i++;
      startAt = i + 1;
    } else field += c;
  }
  if (startAt < text.length) endRecord(text.length);
  return out;
}

/** The CSV with only the data rows that pass `keep`, given each row as
 *  column → value by the header line. The header is always kept. */
export function filterCsv(text: string, keep: (row: Record<string, string>) => boolean): string {
  const records = splitCsv(text);
  if (records.length === 0) return text;
  const [header, ...rows] = records;
  const names = header.fields;
  const kept = rows.filter((r) => keep(Object.fromEntries(names.map((n, i) => [n, r.fields[i] ?? ""]))));
  return [header, ...kept].map((r) => r.raw).join("\r\n") + "\r\n";
}
