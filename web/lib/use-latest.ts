"use client";

import { useLayoutEffect, useRef } from "react";

/**
 * The value of the last render, for a callback that runs later (a request's
 * success handler). A closure would keep the values of the render it was made
 * in: a `set` from useUrlFilters writes over the query string of that render,
 * so it would put back a URL the person has changed since.
 */
export function useLatest<T>(value: T): { readonly current: T } {
  const ref = useRef(value);
  useLayoutEffect(() => {
    ref.current = value;
  });
  return ref;
}
