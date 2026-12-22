"use client";

/**
 * Filters and the open row, read from and written to the URL.
 *
 * Built on `next/navigation`. A page that calls these hooks must sit inside a
 * <Suspense> boundary (Next's rule for `useSearchParams` on a statically
 * rendered page). Changes use `replace`, so typing in a search box does not
 * fill the history with one entry per letter, and never scroll the page.
 */

import { useCallback, useMemo } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import {
  decodeFilters,
  encodeFilters,
  hrefWith,
  withParam,
  type FilterSchema,
  type FilterValue,
  type FilterValues,
} from "./url-filters";

export function useUrlFilters<S extends FilterSchema>(
  schema: S,
  options: { resetKeys?: readonly string[] } = {},
) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const text = search?.toString() ?? "";
  const resetKeys = options.resetKeys;

  const values = useMemo<FilterValues<S>>(() => decodeFilters(text, schema), [text, schema]);

  const set = useCallback(
    (patch: Partial<{ [K in keyof S]: FilterValue | undefined }>) => {
      const next = encodeFilters(text, patch, schema, resetKeys);
      router.replace(hrefWith(pathname, next), { scroll: false });
    },
    [router, pathname, text, schema, resetKeys],
  );

  const clear = useCallback(() => {
    const blank: Record<string, undefined> = {};
    for (const k of Object.keys(schema)) blank[k] = undefined;
    set(blank as Partial<{ [K in keyof S]: FilterValue | undefined }>);
  }, [schema, set]);

  return { values, set, clear };
}

/** One URL parameter as state, for the row a side panel is open on. */
export function useUrlParam(key = "open"): [string | null, (value: string | null) => void] {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const text = search?.toString() ?? "";
  const value = search?.get(key) ?? null;
  const setValue = useCallback(
    (next: string | null) => {
      router.replace(hrefWith(pathname, withParam(text, key, next)), { scroll: false });
    },
    [router, pathname, text, key],
  );
  return [value, setValue];
}
