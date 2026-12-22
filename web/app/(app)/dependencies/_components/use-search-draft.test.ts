import { describe, expect, it, vi } from "vitest";

import { SearchDraft } from "./use-search-draft";

function fakeTimers() {
  let next = 1;
  const due = new Map<number, () => void>();
  return {
    timers: {
      set: (fn: () => void) => { const h = next++; due.set(h, fn); return h; },
      clear: (h: unknown) => { due.delete(h as number); },
    },
    flush: () => { for (const [h, fn] of [...due]) { due.delete(h); fn(); } },
    pending: () => due.size,
  };
}

describe("SearchDraft", () => {
  it("commits only the last text once typing stops", () => {
    const commit = vi.fn();
    const t = fakeTimers();
    const d = new SearchDraft(commit, 250, t.timers);
    for (const v of ["r", "re", "rea", "reac", "react"]) d.typed(v);
    expect(commit).not.toHaveBeenCalled();
    expect(t.pending()).toBe(1);
    t.flush();
    expect(commit).toHaveBeenCalledTimes(1);
    expect(commit).toHaveBeenCalledWith("react");
  });

  it("cancel drops the waiting commit", () => {
    const commit = vi.fn();
    const t = fakeTimers();
    const d = new SearchDraft(commit, 250, t.timers);
    d.typed("x");
    d.cancel();
    t.flush();
    expect(commit).not.toHaveBeenCalled();
  });
});
