"use client";

import { useEffect, useRef, useState } from "react";

/**
 * The search box's own text, written to the URL a moment after typing stops.
 *
 * Writing every key straight to the URL lost letters when typing fast: each
 * write built the next URL from the parameters of the last render, and the
 * box showed the URL's value, so a key pressed before the router caught up
 * was overwritten by the older text. The box now keeps what was typed and
 * hands it on after `delay` ms; a change from outside (Clear all, back) still
 * reaches the box, unless the person is in the middle of typing.
 */

type Timers = {
  set: (fn: () => void, ms: number) => unknown;
  clear: (handle: unknown) => void;
};

const realTimers: Timers = {
  set: (fn, ms) => setTimeout(fn, ms),
  clear: (h) => clearTimeout(h as ReturnType<typeof setTimeout>),
};

/** The timing rules, without React, so they can be tested on their own. */
export class SearchDraft {
  private handle: unknown = null;

  constructor(
    private readonly commit: (value: string) => void,
    private readonly delay = 250,
    private readonly timers: Timers = realTimers,
  ) {}

  /** A key was typed: (re)start the wait, then commit the latest text. */
  typed(value: string, commit = this.commit) {
    this.cancel();
    this.handle = this.timers.set(() => {
      this.handle = null;
      commit(value);
    }, this.delay);
  }

  cancel() {
    if (this.handle !== null) this.timers.clear(this.handle);
    this.handle = null;
  }
}

export function useSearchDraft(
  committed: string,
  commit: (value: string) => void,
  delay = 250,
): [string, (value: string) => void] {
  const [draft, setDraft] = useState(committed);
  const [shown, setShown] = useState(committed);
  const [typing, setTyping] = useState(false);
  const commitRef = useRef(commit);
  const timing = useRef<SearchDraft | null>(null);

  useEffect(() => {
    commitRef.current = commit;
  }, [commit]);

  useEffect(() => {
    timing.current = new SearchDraft((v) => {
      setTyping(false);
      commitRef.current(v);
    }, delay);
    return () => timing.current?.cancel();
  }, [delay]);

  // A new value from the URL that was not typed here (Clear all, back).
  if (committed !== shown) {
    setShown(committed);
    if (!typing) setDraft(committed);
  }

  const change = (value: string) => {
    setDraft(value);
    setTyping(true);
    timing.current?.typed(value);
  };

  return [draft, change];
}
