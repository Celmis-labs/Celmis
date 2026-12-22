"use client";

import { useEffect, useRef, useState } from "react";

/**
 * A search box whose committed value lives in the URL. Typing updates the box
 * at once and the URL after a short pause, so the list is not refetched, and
 * the history not touched, on every letter. A change of the URL from outside
 * (Clear filters, Back) flows into the box.
 */
export function useSearchText(
  urlValue: string,
  commit: (value: string) => void,
  delayMs = 250,
): [string, (value: string) => void] {
  const [text, setText] = useState(urlValue);
  const committed = useRef(urlValue);
  const commitRef = useRef(commit);
  useEffect(() => {
    commitRef.current = commit;
  });

  useEffect(() => {
    if (urlValue !== committed.current) {
      committed.current = urlValue;
      setText(urlValue);
    }
  }, [urlValue]);

  useEffect(() => {
    if (text === committed.current) return;
    const id = window.setTimeout(() => {
      committed.current = text;
      commitRef.current(text);
    }, delayMs);
    return () => window.clearTimeout(id);
  }, [text, delayMs]);

  return [text, setText];
}
