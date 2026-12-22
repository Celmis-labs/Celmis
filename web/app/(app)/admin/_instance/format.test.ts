import { describe, expect, it } from "vitest";

import { formatBytes, formatDay, formatWhen, sentenceCase } from "./format";

describe("instance formatting", () => {
  it("shows a dash for nothing and the input for a non-date", () => {
    expect(formatWhen(null, "en")).toBe("—");
    expect(formatDay("", "en")).toBe("—");
    expect(formatWhen("not a date", "en")).toBe("not a date");
  });

  it("follows the interface language, not a fixed one", () => {
    const iso = "2026-11-03T14:32:05Z";
    expect(formatDay(iso, "en")).not.toBe(formatDay(iso, "de"));
    expect(formatDay(iso, "de")).toMatch(/2026/);
  });

  it("survives a locale the runtime does not know", () => {
    expect(formatDay("2026-11-03T14:32:05Z", "xx-invalid-locale-tag-zzzzzzzzzz")).toMatch(/2026/);
  });

  it("writes sizes with a unit", () => {
    expect(formatBytes(812, "en")).toBe("812 B");
    expect(formatBytes(2048, "en")).toBe("2 KB");
    expect(formatBytes(5 * 1024 * 1024, "en")).toBe("5 MB");
  });
});

describe("sentenceCase", () => {
  it("capitalises the first letter only, by the language's own rules", () => {
    expect(sentenceCase("active", "en")).toBe("Active");
    expect(sentenceCase("read-only", "en")).toBe("Read-only");
    expect(sentenceCase("", "en")).toBe("");
    // Turkish dotted capital I.
    expect(sentenceCase("iptal", "tr")).toBe("İptal");
  });
});
