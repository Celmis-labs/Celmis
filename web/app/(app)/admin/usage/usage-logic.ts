/**
 * The pure parts of Usage and cost: the view the URL carries, the window a
 * period preset stands for, the drill-down filters, the share column's basis
 * and the budget form's draft. No React and no DOM, so each is tested on its
 * own (usage-logic.test.ts).
 */

import type {
  Budget, SpendBucket, SpendDaily, SpendGroupRow, SpendQuery, SpendSummary,
} from "@/lib/api";

// ─── vocabularies ───────────────────────────────────────────────────────

/** The five dimensions the API can filter on. `provider`, `user` and
 *  `billing` are readable breakdowns but not filters: clicking them would
 *  send a parameter the backend ignores, and a filter that silently does
 *  nothing is worse than no filter. */
export type FilterKey = "surface" | "repo" | "model" | "operation" | "agent";
export type Filters = Partial<Record<FilterKey, string>>;
export const FILTER_KEYS: readonly FilterKey[] = ["surface", "repo", "model", "operation", "agent"];

export type RangePreset = "today" | "d7" | "d30" | "d90" | "month" | "custom";
export const RANGE_PRESETS: readonly RangePreset[] = ["today", "d7", "d30", "d90", "month", "custom"];

export const BUCKETS: readonly SpendBucket[] = ["hour", "day", "week", "month"];

/** What the series bars measure. Cost alone is a flat line for a workspace
 *  running on a Claude subscription, where the work is real and the price
 *  is zero. */
export type Metric = "cost" | "tokens" | "calls";
export const METRICS: readonly Metric[] = ["cost", "tokens", "calls"];

export type Dimension =
  | "surface" | "repo" | "agent" | "operation"
  | "model" | "provider" | "user" | "billing";
export const DIMENSION_KEYS: readonly Dimension[] = [
  "surface", "repo", "agent", "operation", "model", "provider", "user", "billing",
];

/** Which breakdown a dimension reads from the summary, and the filter its
 *  rows set when clicked (none for the three read-only ones). */
export const DIMENSION_ROWS: Record<Dimension, (s: SpendSummary) => SpendGroupRow[]> = {
  surface: (s) => s.by_surface,
  repo: (s) => s.by_repo,
  agent: (s) => s.by_agent,
  operation: (s) => s.by_operation,
  model: (s) => s.by_model,
  provider: (s) => s.by_provider,
  user: (s) => s.by_user,
  billing: (s) => s.by_billing,
};

export const DIMENSION_FILTER: Partial<Record<Dimension, FilterKey>> = {
  surface: "surface", repo: "repo", agent: "agent", operation: "operation", model: "model",
};

/** A null group key comes back from the API as this exact string. It is a
 *  NULL in the ledger, not a value: filtering by it would match nothing. */
export const NULL_KEY = "—";

// ─── the view in the URL ────────────────────────────────────────────────

export type UsageView = {
  range: RangePreset;
  /** `YYYY-MM-DD`, local; only meaningful with `range: "custom"`. */
  since: string;
  until: string;
  bucket: SpendBucket;
  metric: Metric;
  by: Dimension;
  /** Every row of a breakdown rather than the server's top 50. */
  all: boolean;
  filters: Filters;
};

/** Surface first, deliberately: the first question anybody brings to this
 *  page is "where did the money go" at the coarsest useful grain. */
export const DEFAULT_VIEW: UsageView = {
  range: "d30", since: "", until: "", bucket: "day", metric: "cost",
  by: "surface", all: false, filters: {},
};

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

function oneOf<T extends string>(list: readonly T[], v: string | null, fallback: T): T {
  return v !== null && (list as readonly string[]).includes(v) ? (v as T) : fallback;
}

/** The view a query string describes. Anything unknown (a dimension a later
 *  build removed, a hand-edited date) falls back to the default instead of
 *  blanking the page. */
export function parseView(search: string): UsageView {
  const q = new URLSearchParams(search);
  const day = (k: string) => {
    const v = q.get(k) ?? "";
    return ISO_DAY.test(v) ? v : "";
  };
  const filters: Filters = {};
  for (const k of FILTER_KEYS) {
    const v = q.get(k);
    if (v && v !== NULL_KEY) filters[k] = v;
  }
  const range = oneOf(RANGE_PRESETS, q.get("range"), DEFAULT_VIEW.range);
  return {
    range,
    since: range === "custom" ? day("since") : "",
    until: range === "custom" ? day("until") : "",
    bucket: oneOf(BUCKETS, q.get("bucket"), DEFAULT_VIEW.bucket),
    metric: oneOf(METRICS, q.get("metric"), DEFAULT_VIEW.metric),
    by: oneOf(DIMENSION_KEYS, q.get("by"), DEFAULT_VIEW.by),
    all: q.get("all") === "1",
    filters,
  };
}

/** The query string for a view, defaults left out so the plain page is the
 *  plain URL. Parameters the page does not own are kept. */
export function serializeView(view: UsageView, keep = ""): string {
  const q = new URLSearchParams(keep);
  for (const k of ["range", "since", "until", "bucket", "metric", "by", "all", ...FILTER_KEYS]) q.delete(k);
  if (view.range !== DEFAULT_VIEW.range) q.set("range", view.range);
  if (view.range === "custom") {
    if (view.since) q.set("since", view.since);
    if (view.until) q.set("until", view.until);
  }
  if (view.bucket !== DEFAULT_VIEW.bucket) q.set("bucket", view.bucket);
  if (view.metric !== DEFAULT_VIEW.metric) q.set("metric", view.metric);
  if (view.by !== DEFAULT_VIEW.by) q.set("by", view.by);
  if (view.all) q.set("all", "1");
  for (const k of FILTER_KEYS) {
    const v = view.filters[k];
    if (v) q.set(k, v);
  }
  return q.toString();
}

// ─── the window ─────────────────────────────────────────────────────────

function startOfDayIso(d: Date): string {
  const x = new Date(d);
  x.setHours(0, 0, 0, 0);
  return x.toISOString();
}

/**
 * A preset becomes the window both reads share. `since`/`until` win over
 * `days` on the backend, so the presets that mean a calendar boundary
 * ("today", "this month") send an explicit start rather than a day count
 * that would drift with the clock.
 */
export function windowFor(
  preset: RangePreset, customSince: string, customUntil: string, now: Date = new Date(),
): SpendQuery {
  switch (preset) {
    case "today":
      return { days: 1, since: startOfDayIso(now) };
    case "d7":
      return { days: 7 };
    case "d90":
      return { days: 90 };
    case "month":
      return { days: 31, since: new Date(now.getFullYear(), now.getMonth(), 1).toISOString() };
    case "custom": {
      const q: SpendQuery = { days: 30 };
      // Local midnight to local end of day: a person picking 1–3 August means
      // three whole days in their own timezone, not 00:00 UTC to 00:00 UTC.
      if (customSince) q.since = new Date(`${customSince}T00:00:00`).toISOString();
      if (customUntil) q.until = new Date(`${customUntil}T23:59:59`).toISOString();
      return q;
    }
    default:
      return { days: 30 };
  }
}

/** One afternoon read as daily bars is a single bar: picking "today" moves
 *  the bucket to hours, and leaving it moves hours back to days. A choice
 *  that still makes sense is kept. */
export function bucketForPreset(preset: RangePreset, current: SpendBucket): SpendBucket {
  if (preset === "today") return "hour";
  return current === "hour" ? "day" : current;
}

/** The view after a period change, the bucket nudged with it. */
export function withRange(view: UsageView, range: RangePreset): UsageView {
  return { ...view, range, bucket: bucketForPreset(range, view.bucket) };
}

/** The window and the filters as the one object both endpoints read, so the
 *  series can never answer a different question from the tables. */
export function queryFor(view: UsageView, now: Date = new Date()): SpendQuery {
  return {
    ...windowFor(view.range, view.since, view.until, now),
    ...view.filters,
    ...(view.all ? { limit: 500 } : {}),
  };
}

// ─── filters ────────────────────────────────────────────────────────────

/** Clicking the row a filter is already on takes it off again. */
export function toggleFilter(filters: Filters, key: FilterKey, value: string): Filters {
  if (value === NULL_KEY) return filters;
  const next = { ...filters };
  if (next[key] === value) delete next[key];
  else next[key] = value;
  return next;
}

export function removeFilter(filters: Filters, key: FilterKey): Filters {
  const next = { ...filters };
  delete next[key];
  return next;
}

export function activeFilterKeys(filters: Filters): FilterKey[] {
  return FILTER_KEYS.filter((k) => Boolean(filters[k]));
}

/** Where focus goes when the chip of `removed` is taken off: the next
 *  chip's remove button, else the previous one, else nothing (the caller
 *  then focuses the control after the chips). */
export function focusAfterRemove(keys: readonly FilterKey[], removed: FilterKey): FilterKey | null {
  const i = keys.indexOf(removed);
  if (i < 0) return null;
  return keys[i + 1] ?? keys[i - 1] ?? null;
}

// ─── numbers ────────────────────────────────────────────────────────────

export type UsageFormat = {
  /** 1,234 */
  int: (n: number) => string;
  /** A cost figure: four decimals under one dollar, so $0.0001 of a cheap
   *  model does not read as $0.00. */
  usd: (n: number) => string;
  /** One precision for a whole column of costs, so "$1.08" and "$0.6000"
   *  never sit together: cents, unless a non-zero value would read $0.00. */
  usdColumn: (values: readonly number[]) => (n: number) => string;
  /** Money against a budget: always cents ("$61.20"). */
  money: (n: number) => string;
  /** 1.2K: bars carry a label per bucket, full figures would not fit. */
  compact: (n: number) => string;
  /** A share in percent, given as 0–100 ("4.3%", "42%"). */
  share: (pct: number) => string;
  /** An instant, short date and time. */
  dateTime: (iso: string | null | undefined) => string;
  /** A series bucket at the granularity it has. */
  bucket: (raw: string, bucket: SpendBucket) => string;
};

/**
 * Every number and date on the page in the app's language (not the
 * browser's): the locale comes from the i18n provider.
 */
export function formatters(locale: string): UsageFormat {
  const nf = (o: Intl.NumberFormatOptions) => new Intl.NumberFormat(locale, o);
  const int = nf({ maximumFractionDigits: 0 });
  const usd2 = nf({ style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const usd4 = nf({ style: "currency", currency: "USD", minimumFractionDigits: 4, maximumFractionDigits: 4 });
  const compact = nf({ notation: "compact", maximumFractionDigits: 1 });
  const pct1 = nf({ style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const pct0 = nf({ style: "percent", maximumFractionDigits: 0 });
  const dt = new Intl.DateTimeFormat(locale, { dateStyle: "short", timeStyle: "short" });
  const day = new Intl.DateTimeFormat(locale, { day: "2-digit", month: "short" });
  const month = new Intl.DateTimeFormat(locale, { year: "numeric", month: "short" });
  const dateTime = (iso: string | null | undefined) => {
    if (!iso) return "—";
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? iso : dt.format(d);
  };
  return {
    int: (n) => int.format(Math.round(n)),
    usd: (n) => (Math.abs(n) < 1 && n !== 0 ? usd4 : usd2).format(n),
    usdColumn: (values) => {
      const fine = values.some((v) => v !== 0 && Math.abs(v) < 0.005);
      return (n) => (fine ? usd4 : usd2).format(n);
    },
    money: (n) => usd2.format(n),
    compact: (n) => compact.format(Math.round(n)),
    share: (p) => (p < 10 ? pct1 : pct0).format(p / 100),
    dateTime,
    // The hour bucket is a full ISO timestamp; the rest are plain dates, and
    // a plain date must NOT go through `new Date(iso)`, which reads it as UTC
    // midnight and shows the previous day west of Greenwich.
    bucket: (raw, bucket) => {
      if (bucket === "hour") return dateTime(raw);
      const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(raw);
      if (!m) return raw;
      const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
      return (bucket === "month" ? month : day).format(d);
    },
  };
}

export function metricValue(p: SpendDaily, metric: Metric): number {
  if (metric === "cost") return p.cost_usd;
  if (metric === "calls") return p.calls;
  return p.tokens_in + p.tokens_out;
}

/** Nothing recorded in the window: the tiles read "—" and the chart keeps
 *  its frame with a sentence. */
export function isEmptyWindow(s: Pick<SpendSummary, "calls"> | undefined): boolean {
  return !!s && s.calls === 0;
}

/** Whether a series has a single bar worth drawing for this measure. */
export function seriesHasData(points: readonly SpendDaily[], metric: Metric): boolean {
  return points.some((p) => metricValue(p, metric) > 0);
}

/**
 * What the share column is measured against. Cost while anything in the
 * window is metered, then tokens, then calls: a subscription-only workspace
 * would otherwise see a column of 0%.
 */
export function shareBasis(s: Pick<SpendSummary, "cost_usd" | "tokens_in" | "tokens_out">): Metric {
  if (s.cost_usd > 0) return "cost";
  return s.tokens_in + s.tokens_out > 0 ? "tokens" : "calls";
}

export function shareOf(
  row: SpendGroupRow,
  s: Pick<SpendSummary, "cost_usd" | "tokens_in" | "tokens_out" | "calls">,
): number {
  const basis = shareBasis(s);
  const denom = basis === "cost" ? s.cost_usd : basis === "tokens" ? s.tokens_in + s.tokens_out : s.calls;
  if (denom <= 0) return 0;
  const v = basis === "cost" ? row.cost_usd : basis === "tokens" ? row.tokens_in + row.tokens_out : row.calls;
  return (v / denom) * 100;
}

// ─── the budget ─────────────────────────────────────────────────────────

export type BudgetDraft = { cap: string; alertPct: string; hardStop: boolean };

export function draftFrom(b: Budget | undefined): BudgetDraft {
  return {
    cap: String(b?.cap_usd ?? 0),
    alertPct: String(b?.alert_pct ?? 80),
    hardStop: Boolean(b?.hard_stop),
  };
}

export type BudgetErrors = { cap?: "invalid"; alertPct?: "invalid" };

/** The cap is a non-negative number (0 turns it off); the alert is a whole
 *  or decimal percentage from 1 to 100. */
export function validateDraft(d: BudgetDraft): BudgetErrors {
  const errors: BudgetErrors = {};
  const cap = Number(d.cap);
  if (d.cap.trim() === "" || !Number.isFinite(cap) || cap < 0) errors.cap = "invalid";
  const alert = Number(d.alertPct);
  if (d.alertPct.trim() === "" || !Number.isFinite(alert) || alert < 1 || alert > 100) {
    errors.alertPct = "invalid";
  }
  return errors;
}

export function draftBody(d: BudgetDraft): { monthly_usd_cap: number; alert_pct: number; hard_stop: boolean } {
  return { monthly_usd_cap: Number(d.cap), alert_pct: Number(d.alertPct), hard_stop: d.hardStop };
}

/** What the header chip shows: a meter of spent against the cap, or "No
 *  budget set" when there is no cap. Money is rounded to cents so the
 *  meter's numbers read as money. */
export type BudgetChip =
  | { kind: "none" }
  | { kind: "meter"; spent: number; cap: number; threshold: number };

export function budgetChip(b: Budget | undefined): BudgetChip {
  if (!b || !b.enabled || !(b.cap_usd > 0)) return { kind: "none" };
  const cents = (n: number) => Math.round(n * 100) / 100;
  const pct = Number.isFinite(b.alert_pct) && b.alert_pct > 0 ? b.alert_pct : 80;
  return { kind: "meter", spent: cents(b.spent_usd), cap: cents(b.cap_usd), threshold: Math.min(pct, 100) / 100 };
}

/** New model calls are refused: the cap is reached and the hard stop is on. */
export function callsBlocked(b: Budget | undefined): boolean {
  return !!b && b.enabled && b.over_cap && b.hard_stop;
}
