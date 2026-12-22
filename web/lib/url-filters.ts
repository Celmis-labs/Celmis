/**
 * Filters, sort and the open row, kept in the URL: the pure half.
 *
 * A list page that keeps its narrowing in `useState` loses it on reload, on
 * Back and when a link is pasted into chat. These functions turn a query
 * string into typed values and back, and touch nothing else in the query
 * string (an `open` row, a `tab`, a UTM tag), so two features can share one
 * URL. The hook that applies them to the router is `use-url-filters.ts`.
 */

export type FilterSpec = {
  /** The value when the key is absent. It is never written to the URL. */
  default?: string;
  /** Several values under one key (`?label=a&label=b`). */
  multi?: boolean;
};

export type FilterSchema = Record<string, FilterSpec>;
export type FilterValue = string | string[];
export type FilterValues<S extends FilterSchema> = { [K in keyof S]: FilterValue };

type SearchInput = string | URLSearchParams | { toString(): string } | null | undefined;

function toParams(search: SearchInput): URLSearchParams {
  if (search instanceof URLSearchParams) return new URLSearchParams(search);
  const text = search == null ? "" : String(search);
  return new URLSearchParams(text.startsWith("?") ? text.slice(1) : text);
}

/** Read every key of the schema; unknown keys are ignored, a missing key
 *  takes its default (`""` for a single value, `[]` for a multi one). */
export function decodeFilters<S extends FilterSchema>(search: SearchInput, schema: S): FilterValues<S> {
  const params = toParams(search);
  const out: Record<string, FilterValue> = {};
  for (const [key, spec] of Object.entries(schema)) {
    if (spec.multi) {
      const all = params.getAll(key).filter((v) => v !== "");
      out[key] = all.length ? all : spec.default ? [spec.default] : [];
    } else {
      const v = params.get(key);
      // `?status=` with a non-empty default is an explicit "all": the
      // visitor chose no narrowing, which is not the default.
      out[key] = v === null || (v === "" && !spec.default) ? (spec.default ?? "") : v;
    }
  }
  return out as FilterValues<S>;
}

function isDefault(value: FilterValue | undefined, spec: FilterSpec): boolean {
  if (Array.isArray(value)) {
    if (value.length === 0) return true;
    return value.length === 1 && value[0] === spec.default;
  }
  if (value === "") return !spec.default;
  return value === undefined || value === spec.default;
}

/**
 * The query string (no leading `?`) after applying `values` over `current`.
 *
 * - A value equal to its default, or `undefined`, removes the key, so the
 *   unfiltered page has a clean URL. An empty value removes it too, except
 *   when the spec has a non-empty default: then `key=` is written, because
 *   "all" must stay distinguishable from the default.
 * - Keys outside the schema are kept as they are.
 * - `resetKeys` (a page number, a cursor) are dropped whenever a filter in
 *   `values` actually changed: page 4 of the old result means nothing for
 *   the new one.
 */
export function encodeFilters<S extends FilterSchema>(
  current: SearchInput,
  values: Partial<{ [K in keyof S]: FilterValue | undefined }>,
  schema: S,
  resetKeys: readonly string[] = [],
): string {
  const params = toParams(current);
  const before = decodeFilters(params, schema);
  let changed = false;
  for (const [key, spec] of Object.entries(schema)) {
    if (!(key in values)) continue;
    const next = values[key as keyof S];
    const prev = before[key as keyof S];
    const nextNorm = normalise(next, spec);
    // A key whose value did not change keeps its place in the URL.
    if (JSON.stringify(nextNorm) === JSON.stringify(normalise(prev, spec))) continue;
    changed = true;
    if (isDefault(next, spec)) {
      params.delete(key);
    } else if (!spec.multi && !Array.isArray(next) && next === "") {
      // An explicit "all" over a non-empty default: keep it in the URL.
      params.set(key, "");
    } else if (spec.multi) {
      params.delete(key);
      for (const v of Array.isArray(next) ? next : [next as string]) params.append(key, v);
    } else {
      params.set(key, Array.isArray(next) ? (next[0] ?? "") : (next as string));
    }
  }
  if (changed) for (const k of resetKeys) params.delete(k);
  return params.toString();
}

function normalise(v: FilterValue | undefined, spec: FilterSpec): FilterValue {
  if (spec.multi) return Array.isArray(v) ? v : v ? [v] : [];
  return Array.isArray(v) ? (v[0] ?? "") : (v ?? "");
}

/** The query string with one parameter set (`null` or `""` removes it). For
 *  the open row of a side panel, which is not a filter. */
export function withParam(current: SearchInput, key: string, value: string | null | undefined): string {
  const params = toParams(current);
  if (value === null || value === undefined || value === "") params.delete(key);
  else params.set(key, value);
  return params.toString();
}

/** `pathname` plus the query string, or just the pathname when it is empty. */
export function hrefWith(pathname: string, query: string): string {
  return query ? `${pathname}?${query}` : pathname;
}

/** How many filters of the schema are set to something other than their
 *  default; the "2" in "Filters (2)". `skip` leaves out the search box and
 *  the sort, which are not counted as filters. */
export function countActiveFilters<S extends FilterSchema>(
  values: Partial<{ [K in keyof S]: FilterValue | undefined }>,
  schema: S,
  skip: readonly string[] = [],
): number {
  let n = 0;
  for (const [key, spec] of Object.entries(schema)) {
    if (skip.includes(key)) continue;
    const v = values[key as keyof S];
    // An explicit "all" narrows nothing, so it is not an active filter.
    if (v === "" || (Array.isArray(v) && v.length === 0)) continue;
    if (!isDefault(v, spec)) n += 1;
  }
  return n;
}
