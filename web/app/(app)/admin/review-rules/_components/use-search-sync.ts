"use client";

import { useEffect, useReducer, useRef } from "react";

import { initialSearch, reduceSearch, SEARCH_DELAY_MS } from "./rules-logic";

/**
 * A search box whose text lives in the URL (`?q=`) without the URL being its
 * source of truth while someone types. The box keeps its own text; the URL
 * gets it after a short pause, and a change that comes from outside (Clear
 * all, the Back button) reaches the box only when nothing is waiting to be
 * written. The rules are in `rules-logic.ts`.
 */
export function useSearchSync(
  url: string,
  commit: (value: string) => void,
): [string, (value: string) => void] {
  const [state, dispatch] = useReducer(reduceSearch, url, initialSearch);
  // State that follows a prop: React allows updating it while rendering.
  if (url !== state.seenUrl) dispatch({ type: "url", url });

  const commitRef = useRef(commit);
  useEffect(() => {
    commitRef.current = commit;
  });

  useEffect(() => {
    if (!state.pending) return;
    const id = window.setTimeout(() => {
      commitRef.current(state.text);
      dispatch({ type: "committed", text: state.text });
    }, SEARCH_DELAY_MS);
    return () => window.clearTimeout(id);
  }, [state.pending, state.text]);

  return [state.text, (text) => dispatch({ type: "type", text })];
}
