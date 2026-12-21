import { describe, expect, it } from "vitest";

import {
  ChunkCache, compactNumber, dictEntries, filterCsv, formatDuration, formatTokens, formatWhen, modelModes,
  operationOptions, pageRange, sameFilterKey, scanPage, segmentCounts, segmentQuery, segmentTotals, sinceToFromTs,
  splitCsv, toUtcIso, whoWhat,
} from "./audit-logic";

const NOW = new Date("2026-12-21T12:00:00.000Z");

describe("sinceToFromTs", () => {
  it("is nothing for any time", () => {
    expect(sinceToFromTs("", "", NOW)).toBeUndefined();
  });
  it("turns a preset into a UTC instant in the log's own form", () => {
    expect(sinceToFromTs("24h", "", NOW)).toBe("2026-12-20T12:00:00+00:00");
    expect(sinceToFromTs("7d", "", NOW)).toBe("2026-12-14T12:00:00+00:00");
    expect(sinceToFromTs("30d", "", NOW)).toBe("2026-11-21T12:00:00+00:00");
  });
  it("sends a picked day as the day, and nothing until one is picked", () => {
    expect(sinceToFromTs("custom", "2026-12-01", NOW)).toBe("2026-12-01");
    expect(sinceToFromTs("custom", "", NOW)).toBeUndefined();
    expect(sinceToFromTs("custom", "2026-13-45", NOW)).toBeUndefined();
    expect(sinceToFromTs("custom", "yesterday", NOW)).toBeUndefined();
  });
  it("sorts the way the API compares: before every record of that moment", () => {
    const from = toUtcIso(new Date("2026-12-20T04:03:11.900Z"));
    expect(from).toBe("2026-12-20T04:03:11+00:00");
    expect("2026-12-20T04:03:11.123456+00:00" >= from).toBe(true);
    expect("2026-12-20T04:03:10.999999+00:00" >= from).toBe(false);
    expect("2026-12-01T00:00:00.1+00:00" >= "2026-12-01").toBe(true);
  });
});

describe("segmentQuery", () => {
  it("sends what the API can filter and keeps the rest here", () => {
    expect(segmentQuery("all", "")).toEqual({});
    expect(segmentQuery("actions", "")).toEqual({ mode: "action" });
    expect(segmentQuery("model", "qa")).toEqual({ mode: "qa" });
    const model = segmentQuery("model", "").predicate!;
    expect(model({ mode: "qa" })).toBe(true);
    expect(model({ mode: "action" })).toBe(false);
    const errors = segmentQuery("errors", "");
    expect(errors.mode).toBeUndefined();
    expect(errors.predicate!({ mode: "action", error: "denied" })).toBe(true);
    expect(errors.predicate!({ mode: "qa", error: "" })).toBe(false);
    expect(errors.predicate!({ mode: "qa", error: null })).toBe(false);
  });
  it("lists model modes without the action mode", () => {
    expect(modelModes(["action", "batch", "qa", ""])).toEqual(["batch", "qa"]);
  });
});

describe("segment totals and counts", () => {
  const base = { total_calls: 312, input_tokens: 9000, output_tokens: 3000, errors: 6 };
  const actions = { total_calls: 205, input_tokens: 0, output_tokens: 0, errors: 2 };
  const mode = { total_calls: 40, input_tokens: 4000, output_tokens: 1000, errors: 1 };
  it("derives model calls as all minus actions", () => {
    expect(segmentTotals("model", "", { base, actions })).toEqual({ records: 107, tokensIn: 9000, tokensOut: 3000 });
    expect(segmentTotals("model", "", { base })).toBeUndefined();
  });
  it("uses the matching stats for every other view", () => {
    expect(segmentTotals("all", "", { base, actions })).toEqual({ records: 312, tokensIn: 9000, tokensOut: 3000 });
    expect(segmentTotals("actions", "", { base, actions })).toEqual({ records: 205, tokensIn: 0, tokensOut: 0 });
    expect(segmentTotals("model", "qa", { base, actions, mode })).toEqual({ records: 40, tokensIn: 4000, tokensOut: 1000 });
    expect(segmentTotals("errors", "", { base, actions })).toEqual({ records: 6 });
  });
  it("puts a number on each segment once the stats are there", () => {
    expect(segmentCounts({ base, actions })).toEqual({ all: 312, model: 107, actions: 205, errors: 6 });
    expect(segmentCounts({ base })).toEqual({ all: 312, model: undefined, actions: undefined, errors: 6 });
  });
});

describe("scanPage", () => {
  const log = Array.from({ length: 25 }, (_, i) => ({ id: i, error: i % 4 === 0 ? "x" : null }));
  const calls: Array<[number, number]> = [];
  const fetchChunk = async (offset: number, limit: number) => {
    calls.push([offset, limit]);
    return log.slice(offset, offset + limit);
  };
  const isError = (r: { error: string | null }) => Boolean(r.error);

  it("is the server's page when nothing is filtered here", async () => {
    calls.length = 0;
    const r = await scanPage(fetchChunk, { start: 20, pageSize: 5 });
    expect(r.rows.map((x) => x.id)).toEqual([20, 21, 22, 23, 24]);
    expect(r).toMatchObject({ nextOffset: 25, more: true });
    expect(calls).toEqual([[20, 5]]);
    const end = await scanPage(fetchChunk, { start: 25, pageSize: 5 });
    expect(end).toMatchObject({ rows: [], more: false });
  });
  it("fills a page from several chunks and says where the next one starts", async () => {
    calls.length = 0;
    const r = await scanPage(fetchChunk, { start: 0, pageSize: 3, predicate: isError, chunkSize: 5 });
    expect(r.rows.map((x) => x.id)).toEqual([0, 4, 8]);
    expect(r).toMatchObject({ nextOffset: 9, more: true, read: 9 });
    expect(calls).toEqual([[0, 5], [5, 5]]);
    calls.length = 0;
    const next = await scanPage(fetchChunk, { start: r.nextOffset, pageSize: 3, predicate: isError, chunkSize: 5 });
    expect(next.rows.map((x) => x.id)).toEqual([12, 16, 20]);
    // Next starts inside the chunk the last page stopped in, at its aligned
    // offset, so a cache in front of the fetch can answer it.
    expect(calls[0]).toEqual([5, 5]);
    const last = await scanPage(fetchChunk, { start: next.nextOffset, pageSize: 3, predicate: isError, chunkSize: 5 });
    expect(last.rows.map((x) => x.id)).toEqual([24]);
    expect(last).toMatchObject({ nextOffset: 25, more: false });
  });
  it("stops after a bounded read and carries on from there", async () => {
    const r = await scanPage(fetchChunk, { start: 1, pageSize: 3, predicate: isError, chunkSize: 2, maxChunks: 1 });
    expect(r).toMatchObject({ rows: [], nextOffset: 2, more: true, read: 1 });
  });
  it("stops once the known total is found instead of reading to the end", async () => {
    calls.length = 0;
    const r = await scanPage(fetchChunk, { start: 0, pageSize: 50, predicate: isError, chunkSize: 5, remaining: 2 });
    expect(r.rows.map((x) => x.id)).toEqual([0, 4]);
    expect(r).toMatchObject({ nextOffset: 5, more: false });
    expect(calls).toEqual([[0, 5]]);
    const none = await scanPage(fetchChunk, { start: 9, pageSize: 50, predicate: isError, remaining: 0 });
    expect(none).toMatchObject({ rows: [], more: false, read: 0 });
  });
  it("is served by a chunk cache on the way back", async () => {
    const cache = new ChunkCache<{ id: number; error: string | null }>();
    calls.length = 0;
    const cached = async (offset: number, limit: number) => {
      const key = `${offset}|${limit}`;
      const hit = cache.get(key);
      if (hit) return hit;
      const recs = await fetchChunk(offset, limit);
      cache.set(key, recs);
      return recs;
    };
    await scanPage(cached, { start: 0, pageSize: 3, predicate: isError, chunkSize: 5 });
    await scanPage(cached, { start: 9, pageSize: 3, predicate: isError, chunkSize: 5 });
    const before = calls.length;
    await scanPage(cached, { start: 0, pageSize: 3, predicate: isError, chunkSize: 5 });
    expect(calls.length).toBe(before);
  });
});

describe("pageRange", () => {
  it("reads 1–50 of 312 and knows the last page", () => {
    expect(pageRange(0, 50, 312, true)).toEqual({ from: 1, to: 50, total: 312, hasNext: true, stale: false });
    expect(pageRange(300, 12, 312, false)).toEqual({ from: 301, to: 312, total: 312, hasNext: false, stale: false });
  });
  it("never shows a range past its total", () => {
    // The stats said 535, the log grew to 538 while paging.
    expect(pageRange(500, 38, 535, false)).toEqual({ from: 501, to: 538, total: 538, hasNext: false, stale: false });
    expect(pageRange(500, 50, 535, true)).toEqual({ from: 501, to: 550, total: undefined, hasNext: true, stale: true });
    // Stats said 30, the first page already holds 50 and there is more.
    expect(pageRange(0, 50, 30, true)).toEqual({ from: 1, to: 50, total: undefined, hasNext: true, stale: true });
    expect(pageRange(500, 35, 535, true)).toEqual({ from: 501, to: 535, total: 535, hasNext: false, stale: false });
    // The stats count more than the log turned out to hold.
    expect(pageRange(50, 20, 500, false)).toEqual({ from: 51, to: 70, total: 70, hasNext: false, stale: false });
  });
  it("leaves the total out when nothing knows it", () => {
    expect(pageRange(50, 50, undefined, true)).toEqual({ from: 51, to: 100, total: undefined, hasNext: true, stale: false });
    expect(pageRange(0, 0, 0, false)).toEqual({ from: 0, to: 0, total: 0, hasNext: false, stale: false });
  });
});

describe("sameFilterKey", () => {
  it("keeps rows only while paging inside one filter", () => {
    const k = (seg: string, repo: string | undefined, offset: number) => ["audit", "page", seg, "", { repo }, offset];
    expect(sameFilterKey(k("all", undefined, 0), k("all", undefined, 50))).toBe(true);
    expect(sameFilterKey(k("all", undefined, 0), k("model", undefined, 0))).toBe(false);
    expect(sameFilterKey(k("all", "a/b", 50), k("all", undefined, 50))).toBe(false);
    expect(sameFilterKey(undefined, k("all", undefined, 0))).toBe(false);
  });
});

describe("ChunkCache", () => {
  it("drops the oldest chunk past its size", () => {
    const c = new ChunkCache<number>(2);
    c.set("a", [1]);
    c.set("b", [2]);
    c.set("c", [3]);
    expect(c.get("a")).toBeUndefined();
    expect(c.get("c")).toEqual([3]);
    expect(c.size).toBe(2);
  });
  it("forgets a chunk after a minute", () => {
    let now = 0;
    const c = new ChunkCache<number>(10, 60_000, () => now);
    c.set("a", [1]);
    now = 59_000;
    expect(c.get("a")).toEqual([1]);
    now = 61_000;
    expect(c.get("a")).toBeUndefined();
  });
});

describe("cells", () => {
  it("leaves empty cells empty, not 0→0 or 0ms", () => {
    expect(formatTokens(0, 0)).toBe("");
    expect(formatTokens(undefined, null)).toBe("");
    expect(formatDuration(0)).toBe("");
    expect(formatDuration(null)).toBe("");
    expect(whoWhat({ actor: null, repo: null })).toBe("");
  });
  it("writes tokens compactly", () => {
    expect(formatTokens(1234, 300)).toBe("1.2k → 300");
    expect(formatTokens(0, 12)).toBe("0 → 12");
    expect(compactNumber(950)).toBe("950");
    expect(compactNumber(48_210)).toBe("48.2k");
    expect(compactNumber(250_400)).toBe("250k");
    expect(compactNumber(3_400_000)).toBe("3.4M");
  });
  it("writes durations in the unit that reads", () => {
    expect(formatDuration(850)).toBe("850 ms");
    expect(formatDuration(4100)).toBe("4.1 s");
    expect(formatDuration(125_000)).toBe("2 min 5 s");
    expect(formatDuration(120_000)).toBe("2 min");
  });
  it("names the person and the repository it has", () => {
    expect(whoWhat({ actor: "ana@example.com", repo: null })).toBe("ana@example.com");
    expect(whoWhat({ actor: null, repo: "org/sandbox" })).toBe("org/sandbox");
    expect(whoWhat({ actor: "ana", repo: "org/sandbox" })).toBe("ana · org/sandbox");
  });
  it("shows seconds for today and the date otherwise", () => {
    const now = new Date(2026, 11, 21, 12, 0, 0);
    expect(formatWhen(new Date(2026, 11, 21, 4, 3, 11).toISOString(), now, "en-GB")).toBe("04:03:11");
    expect(formatWhen(new Date(2026, 11, 20, 23, 59, 0).toISOString(), now, "en-GB")).toBe("20/12, 23:59");
    expect(formatWhen("not a date", now, "en-GB")).toBe("not a date");
  });
  it("groups operations by their prefix", () => {
    expect(operationOptions(["review.agent", "ask", "auth.login", "auth.logout"])).toEqual([
      { value: "ask", label: "ask" },
      { value: "auth.login", label: "auth.login", group: "auth" },
      { value: "auth.logout", label: "auth.logout", group: "auth" },
      { value: "review.agent", label: "review.agent", group: "review" },
    ]);
  });
  it("lists dict fields as text", () => {
    expect(dictEntries({ emails: 2, keys: 0, note: "x", none: null, list: ["a"] })).toEqual([
      ["emails", "2"], ["keys", "0"], ["note", "x"], ["list", '["a"]'],
    ]);
    expect(dictEntries(null)).toEqual([]);
  });
});

describe("CSV", () => {
  const csv = [
    "request_id,mode,operation,error",
    "a,qa,ask,",
    'b,action,auth.login,"denied, twice"',
    'c,batch,generate,"line one\r\nline ""two"""',
    "",
  ].join("\r\n");

  it("splits quoted fields whole", () => {
    const recs = splitCsv(csv);
    expect(recs.map((r) => r.fields)).toEqual([
      ["request_id", "mode", "operation", "error"],
      ["a", "qa", "ask", ""],
      ["b", "action", "auth.login", "denied, twice"],
      ["c", "batch", "generate", 'line one\r\nline "two"'],
    ]);
  });
  it("keeps the header and the rows that pass, as they were written", () => {
    const errors = filterCsv(csv, (r) => Boolean(r.error));
    expect(errors).toBe([
      "request_id,mode,operation,error",
      'b,action,auth.login,"denied, twice"',
      'c,batch,generate,"line one\r\nline ""two"""',
      "",
    ].join("\r\n"));
    const model = filterCsv(csv, (r) => r.mode !== "action");
    expect(splitCsv(model).map((r) => r.fields[0])).toEqual(["request_id", "a", "c"]);
    expect(filterCsv("", () => true)).toBe("");
  });
});
