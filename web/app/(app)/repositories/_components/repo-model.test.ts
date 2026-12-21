import { describe, expect, it } from "vitest";

import { formatWhen, isUpload, tabFor, tabsFor } from "./repo-model";

const upload = { provider: "upload" };
const github = { provider: "github" };

describe("an uploaded repository", () => {
  it("is recognised by its provider", () => {
    expect(isUpload(upload)).toBe(true);
    expect(isUpload(github)).toBe(false);
  });

  it("has no pull requests or webhook tab", () => {
    expect(tabsFor(upload)).toEqual(["overview", "branches", "access"]);
    expect(tabsFor(github)).toContain("pulls");
    expect(tabsFor(github)).toContain("webhook");
  });

  it("falls back to the overview when a hidden tab is asked for", () => {
    expect(tabFor("webhook", upload)).toBe("overview");
    expect(tabFor("pulls", upload)).toBe("overview");
    expect(tabFor("webhook", github)).toBe("webhook");
    expect(tabFor("nonsense", github)).toBe("overview");
    expect(tabFor(null, undefined)).toBe("overview");
  });
});

describe("formatWhen", () => {
  const iso = "2026-12-21T14:32:00Z";
  it("follows the interface language, not the browser's", () => {
    expect(formatWhen(iso, "en")).not.toBe(formatWhen(iso, "uk"));
    expect(formatWhen(iso, "uk")).toMatch(/\.26/);
  });
  it("says nothing for an empty or unreadable value", () => {
    expect(formatWhen(null, "uk")).toBe("—");
    expect(formatWhen("not a date", "uk")).toBe("not a date");
  });
});
