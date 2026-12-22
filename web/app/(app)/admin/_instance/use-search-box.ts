"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { SEARCH_PAUSE_MS, SearchBoxSync } from "./search-box";

/**
 * Text for a search box whose value is kept in the URL (`urlValue`, written by
 * `writeUrl`). Returns the text to show and the handler for typing. See
 * `SearchBoxSync` for the rules; this is only the React and timer half.
 */
export function useSearchBox(
  urlValue: string,
  writeUrl: (value: string) => void,
  pauseMs: number = SEARCH_PAUSE_MS,
): [string, (value: string) => void] {
  const [text, setText] = useState(urlValue);
  const sync = useRef<SearchBoxSync | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const write = useRef(writeUrl);

  useEffect(() => {
    write.current = writeUrl;
  });
  useEffect(() => {
    if (!sync.current) sync.current = new SearchBoxSync(urlValue);
    const shown = sync.current.fromUrl(urlValue);
    if (shown !== null) setText(shown);
  }, [urlValue]);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const onType = useCallback(
    (value: string) => {
      setText(value);
      if (!sync.current) sync.current = new SearchBoxSync(urlValue);
      sync.current.type(value);
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => {
        const out = sync.current?.take();
        if (out !== null && out !== undefined) write.current(out);
      }, pauseMs);
    },
    [pauseMs, urlValue],
  );

  return [text, onType];
}
