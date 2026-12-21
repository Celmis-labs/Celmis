import { describe, expect, it } from "vitest";

import { formatDateTime } from "./format";
import { formatDuration } from "./review-stages";

describe("review durations and times follow the app locale", () => {
  it("keeps the English wording when no locale is given", () => {
    expect(formatDuration(198_000)).toBe("3m 18s");
    expect(formatDuration(850)).toBe("850 ms");
    expect(formatDuration(null)).toBe("—");
  });

  it("writes the units in the active language", () => {
    const uk = formatDuration(198_000, "uk");
    expect(uk).not.toMatch(/\dm\b|\ds\b/);
    expect(uk).toMatch(/[хм]/);
    expect(formatDuration(850, "uk")).toMatch(/мс/);
    expect(formatDuration(12_000, "uk")).toMatch(/с/);
  });

  it("formats a timestamp in the given locale, not the browser's", () => {
    const iso = "2026-12-21T12:00:00Z";
    expect(formatDateTime(iso, "en-US")).toMatch(/\d{1,2}\/\d{1,2}\/\d{2}/);
    expect(formatDateTime(iso, "uk")).toMatch(/\d{2}\.\d{2}\.\d{2}/);
  });
});
