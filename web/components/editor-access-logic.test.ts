import { describe, expect, it } from "vitest";

import {
  formatAgo, formatDay, splitTokens, tokenName, tokenRepoCount, tokenState,
} from "./editor-access-logic";

const NOW = Date.parse("2026-12-21T12:00:00Z");

describe("formatAgo", () => {
  it("says minutes, hours and days in the interface language", () => {
    expect(formatAgo("2026-12-21T11:58:00Z", "en", NOW)).toBe("2 minutes ago");
    expect(formatAgo("2026-12-21T09:00:00Z", "en", NOW)).toBe("3 hours ago");
    expect(formatAgo("2026-12-20T12:00:00Z", "en", NOW)).toBe("yesterday");
    expect(formatAgo("2026-12-21T11:59:50Z", "en", NOW)).toBe("now");
  });
  it("is not English when the language is not", () => {
    expect(formatAgo("2026-12-21T09:00:00Z", "de", NOW)).toBe("vor 3 Stunden");
  });
  it("falls back to the day past two weeks, and to a dash with no date", () => {
    expect(formatAgo("2026-11-01T12:00:00Z", "en", NOW)).toBe(formatDay("2026-11-01T12:00:00Z", "en"));
    expect(formatAgo(null, "en", NOW)).toBe("—");
  });
});

describe("formatDay", () => {
  it("formats in the given language and survives a bad one", () => {
    expect(formatDay("2026-12-20T10:00:00Z", "en")).toContain("2026");
    expect(formatDay("2026-12-20T10:00:00Z", "not a locale!!")).toBe("2026-12-20");
    expect(formatDay("nonsense", "en")).toBe("nonsense");
  });
});

describe("tokens", () => {
  it("names the three states and treats an unknown word as expired", () => {
    expect(tokenState({ status: "active" })).toBe("active");
    expect(tokenState({ status: "revoked" })).toBe("revoked");
    expect(tokenState({ status: "expired" })).toBe("expired");
    expect(tokenState({ status: "weird" })).toBe("expired");
  });
  it("keeps live tokens apart from ended ones", () => {
    const rows = [{ status: "expired", n: 1 }, { status: "active", n: 2 }, { status: "revoked", n: 3 }];
    const { live, ended } = splitTokens(rows);
    expect(live.map((r) => r.n)).toEqual([2]);
    expect(ended.map((r) => r.n)).toEqual([1, 3]);
  });
  it("counts what the patterns match, else the patterns", () => {
    expect(tokenRepoCount({ matched_repos: ["a", "b"], repos: ["*"] })).toBe(2);
    expect(tokenRepoCount({ matched_repos: [], repos: ["a/*", "b"] })).toBe(2);
  });
  it("names a token by its label or the end of its id", () => {
    expect(tokenName({ label: " CI ", id: "abcd1234" })).toBe("CI");
    expect(tokenName({ label: "", id: "abcd1234" })).toBe("…1234");
  });
});
