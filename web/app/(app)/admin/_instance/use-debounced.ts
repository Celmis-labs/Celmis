"use client";

import { useEffect, useState } from "react";

/** `value`, but only after it has stopped changing for `ms`: one request per
 *  pause, not one per key. */
export function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const h = window.setTimeout(() => setV(value), ms);
    return () => window.clearTimeout(h);
  }, [value, ms]);
  return v;
}
