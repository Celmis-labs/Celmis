"use client";

/**
 * A background job started from Setup (an index, a documentation run), kept
 * across a reload: the start is remembered in sessionStorage, so the step
 * still says "running" afterwards, and it stops being believed after a limit.
 */

import { useCallback, useState } from "react";

import { decodeJob, encodeJob, jobPhase, type JobMark, type JobPhase } from "./setup-logic";

const read = (key: string): JobMark | null => {
  try { return decodeJob(window.sessionStorage.getItem(key)); } catch { return null; }
};

export function useSetupJob(
  prefix: string, slug: string | undefined, limitMs: number, error: string | null | undefined,
): { phase: JobPhase; start: (forSlug?: string) => void; stop: () => void; expired: () => boolean } {
  const key = `${prefix}:${slug ?? ""}`;
  const [mark, setMark] = useState<JobMark | null>(() => (typeof window === "undefined" ? null : read(key)));
  // The repository can change under the step (the first one is added here):
  // the mark follows the key (state that follows a prop, set while rendering).
  const [keyed, setKeyed] = useState(key);
  if (keyed !== key) {
    setKeyed(key);
    setMark(typeof window === "undefined" ? null : read(key));
  }
  const [now, setNow] = useState(() => Date.now());

  const stop = useCallback(() => {
    try { window.sessionStorage.removeItem(key); } catch { /* not persisted */ }
    setMark(null);
  }, [key]);
  const start = useCallback((forSlug?: string) => {
    const m: JobMark = { startedAt: Date.now(), baseline: error ?? "" };
    const k = forSlug ? `${prefix}:${forSlug}` : key;
    try { window.sessionStorage.setItem(k, encodeJob(m)); } catch { /* not persisted */ }
    setNow(Date.now());
    if (k === key) setMark(m);
  }, [prefix, key, error]);
  // Read at each poll tick, so the limit is noticed without a timer of its own.
  const expired = useCallback(() => {
    const t = Date.now();
    setNow(t);
    return !!mark && t - mark.startedAt > limitMs;
  }, [mark, limitMs]);

  return { phase: jobPhase(mark, now, limitMs, error), start, stop, expired };
}
