"use client";

import { useSyncExternalStore } from "react";

/**
 * Does the viewport match a CSS media query? `serverValue` is what the server
 * render (and the first client render, so hydration agrees) assumes; the real
 * answer follows at once after hydration and on every resize.
 */
export function useMediaQuery(query: string, serverValue = true): boolean {
  return useSyncExternalStore(
    (notify) => {
      const mq = window.matchMedia(query);
      mq.addEventListener("change", notify);
      return () => mq.removeEventListener("change", notify);
    },
    () => window.matchMedia(query).matches,
    () => serverValue,
  );
}

/** Wider than a phone (768px, Tailwind's `md`). */
export function useIsDesktop(serverValue = true): boolean {
  return useMediaQuery("(min-width: 768px)", serverValue);
}
