"use client";

import { useSyncExternalStore } from "react";

/** True while the viewport matches the query. Server and first paint say
 *  `false`, so the narrow layout is what is hydrated and a wide screen
 *  switches over once the client has the answer. */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (notify) => {
      const mq = window.matchMedia(query);
      mq.addEventListener("change", notify);
      return () => mq.removeEventListener("change", notify);
    },
    () => window.matchMedia(query).matches,
    () => false,
  );
}
