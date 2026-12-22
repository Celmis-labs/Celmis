/** The pure half of FilterBar and SearchField. */

import { isTypingTarget, type KeyLike, type TargetLike } from "./data-table-logic";

export type FilterOption = { value: string; label: string };
export type FilterLike = { id: string; label: string; value: string; options: readonly FilterOption[] };

/** `/` focuses the search box, unless the key is going into a text field or
 *  is part of a chord (Cmd+/ and Ctrl+/ are the browser's and the app's). */
export function isSearchShortcut(e: KeyLike & { defaultPrevented?: boolean; target?: TargetLike }): boolean {
  if (e.key !== "/" || e.defaultPrevented) return false;
  if (e.ctrlKey || e.metaKey || e.altKey) return false;
  return !isTypingTarget(e.target);
}

export type FilterChip = { id: string; filterLabel: string; valueLabel: string };

/** One chip per filter that is set (its value is not the empty "all" value),
 *  in the order the filters are shown. A value the options no longer list
 *  shows as itself: a stale link must not hide that it is filtering. */
export function activeChips(filters: readonly FilterLike[]): FilterChip[] {
  return filters
    .filter((f) => f.value !== "")
    .map((f) => ({
      id: f.id,
      filterLabel: f.label,
      valueLabel: f.options.find((o) => o.value === f.value)?.label ?? f.value,
    }));
}

/** The filters shown in the bar and the ones folded under "More filters". */
export function splitFilters<F>(filters: readonly F[], max = 4): { shown: F[]; more: F[] } {
  return { shown: filters.slice(0, max), more: filters.slice(max) };
}
