import { describe, expect, it } from "vitest";

import {
  fileAndLine, groupInOrder, parseRecent, parseScope, pushRecent, searchableQuery, TextToUrl,
} from "./search-logic";

/** A clock the test moves by hand. */
function fakeTimers() {
  let now = 0;
  let next = 1;
  const jobs = new Map<number, { at: number; fn: () => void }>();
  return {
    timers: {
      set: (fn: () => void, ms: number) => { const id = next++; jobs.set(id, { at: now + ms, fn }); return id; },
      clear: (h: unknown) => { jobs.delete(h as number); },
    },
    advance(ms: number) {
      now += ms;
      for (const [id, job] of [...jobs]) if (job.at <= now) { jobs.delete(id); job.fn(); }
    },
  };
}

describe("TextToUrl", () => {
  it("writes once, after the pause, with the last text", () => {
    const clock = fakeTimers();
    const written: string[] = [];
    const sync = new TextToUrl((v) => written.push(v), 250, clock.timers);
    sync.schedule("p"); clock.advance(100);
    sync.schedule("pa"); clock.advance(100);
    sync.schedule("pay"); clock.advance(249);
    expect(written).toEqual([]);
    expect(sync.pending).toBe(true);
    clock.advance(1);
    expect(written).toEqual(["pay"]);
    expect(sync.pending).toBe(false);
  });

  it("flush writes at once and drops the waiting write", () => {
    const clock = fakeTimers();
    const written: string[] = [];
    const sync = new TextToUrl((v) => written.push(v), 250, clock.timers);
    sync.schedule("pay");
    sync.flush("payment");
    clock.advance(1000);
    expect(written).toEqual(["payment"]);
  });

  it("does not adopt the echo of its own write, even when it arrives late", () => {
    const clock = fakeTimers();
    const sync = new TextToUrl(() => undefined, 250, clock.timers);
    sync.flush("ab");
    sync.flush("abc");
    // The URL answers with the OLDER value while the box already shows "abc".
    expect(sync.observe("ab", "abc")).toBeNull();
    expect(sync.observe("abc", "abc")).toBeNull();
  });

  it("adopts an outside change when nothing is waiting", () => {
    const clock = fakeTimers();
    const sync = new TextToUrl(() => undefined, 250, clock.timers);
    sync.flush("abc");
    sync.observe("abc", "abc");
    expect(sync.observe("", "abc")).toBe(""); // "Clear all", or Back
    expect(sync.observe("zzz", "abc")).toBe("zzz");
  });

  it("lets the person win while a write is waiting", () => {
    const clock = fakeTimers();
    const sync = new TextToUrl(() => undefined, 250, clock.timers);
    sync.schedule("abcd");
    expect(sync.observe("old", "abcd")).toBeNull();
  });

  it("returns nothing when the outside value is what the box already shows", () => {
    const sync = new TextToUrl(() => undefined);
    expect(sync.observe("same", "same")).toBeNull();
  });
});

describe("parseScope", () => {
  it("accepts the three scopes and falls back for anything else", () => {
    expect(parseScope("docs")).toBe("docs");
    expect(parseScope("nope")).toBe("code");
    expect(parseScope(null, "packs")).toBe("packs");
  });
});

describe("recent searches", () => {
  it("keeps five, newest first, without repeats", () => {
    let list: string[] = [];
    for (const q of ["aa", "bb", "cc", "dd", "ee", "ff", "BB"]) list = pushRecent(list, q);
    expect(list).toEqual(["BB", "ff", "ee", "dd", "cc"]);
  });

  it("ignores a query too short to search", () => {
    expect(pushRecent(["abc"], " a ")).toEqual(["abc"]);
  });

  it("reads whatever was stored without throwing", () => {
    expect(parseRecent(null)).toEqual([]);
    expect(parseRecent("{")).toEqual([]);
    expect(parseRecent('{"a":1}')).toEqual([]);
    expect(parseRecent('["abc", 4, "x", "def"]')).toEqual(["abc", "def"]);
  });
});

describe("results", () => {
  it("groups in first-seen order", () => {
    const groups = groupInOrder([{ r: "b", n: 1 }, { r: "a", n: 2 }, { r: "b", n: 3 }], (x) => x.r);
    expect(groups.map((g) => [g.key, g.items.map((i) => i.n)])).toEqual([["b", [1, 3]], ["a", [2]]]);
  });

  it("writes file and line", () => {
    expect(fileAndLine("api/users.py", 42)).toBe("api/users.py:42");
    expect(fileAndLine("api/users.py", 0)).toBe("api/users.py");
  });

  it("searches only text of two characters or more", () => {
    expect(searchableQuery(" a ")).toBe("");
    expect(searchableQuery(" ab ")).toBe("ab");
  });
});
