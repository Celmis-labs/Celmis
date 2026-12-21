"use client";

/**
 * The page's view (period, granularity, measure, breakdown, filters) IS the
 * query string: read with useSyncExternalStore, written with
 * history.replaceState. Three filters deep is a real piece of work; in the
 * URL it survives a reload and can be sent to a colleague. replaceState
 * rather than the router: a router navigation would re-request the route
 * for a change only this page reads, and useSearchParams would need a
 * Suspense boundary around the whole page.
 */

import { useCallback, useMemo, useSyncExternalStore } from "react";

import { useI18n } from "@/lib/i18n";

import { formatters, parseView, serializeView, type UsageFormat, type UsageView } from "./usage-logic";

const CHANGED = "celmis:usage-view";

function subscribe(onChange: () => void): () => void {
  window.addEventListener("popstate", onChange);
  window.addEventListener(CHANGED, onChange);
  return () => {
    window.removeEventListener("popstate", onChange);
    window.removeEventListener(CHANGED, onChange);
  };
}

const readSearch = () => window.location.search;
const serverSearch = () => "";

export function useUsageView(): [UsageView, (next: (v: UsageView) => UsageView) => void] {
  const search = useSyncExternalStore(subscribe, readSearch, serverSearch);
  const view = useMemo(() => parseView(search), [search]);
  const update = useCallback((next: (v: UsageView) => UsageView) => {
    const current = parseView(window.location.search);
    const qs = serializeView(next(current), window.location.search);
    const { pathname, hash } = window.location;
    // The router keeps its own entry in history.state; it is passed through.
    window.history.replaceState(window.history.state, "", `${pathname}${qs ? `?${qs}` : ""}${hash}`);
    window.dispatchEvent(new Event(CHANGED));
  }, []);
  return [view, update];
}

const noop = () => () => {};

/** False during the server render and hydration, true after. The reads wait
 *  for it, so a page opened from a link does not first ask for the default
 *  view and then for the one in its URL. */
export function useHydrated(): boolean {
  return useSyncExternalStore(noop, () => true, () => false);
}

/** Numbers and dates in the app's language, not the browser's. */
export function useUsageFormat(): UsageFormat {
  const { locale } = useI18n();
  return useMemo(() => formatters(locale), [locale]);
}
