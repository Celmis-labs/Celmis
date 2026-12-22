import { describe, expect, it } from "vitest";

import {
  SECTION_IDS, modelsAnchorHref, sectionFromParam, sectionsFor, settingsHref,
} from "@/lib/review-settings-routes";

describe("review settings sections", () => {
  it("lists delivery at the workspace and not at a repository", () => {
    expect(sectionsFor(false)).toContain("delivery");
    expect(sectionsFor(true)).not.toContain("delivery");
  });

  it("lists the repository-only section at a repository and not at the workspace", () => {
    expect(sectionsFor(true)).toContain("advanced");
    expect(sectionsFor(false)).not.toContain("advanced");
  });

  it("keeps the order of the sections", () => {
    expect(sectionsFor(false)).toEqual(SECTION_IDS.filter((s) => s !== "advanced"));
  });

  it("opens delivery for a workspace link and falls back to general for a repository", () => {
    expect(sectionFromParam("delivery", false)).toBe("delivery");
    expect(sectionFromParam("delivery", true)).toBe("general");
  });

  it("still resolves the older section links", () => {
    expect(sectionFromParam("prompts", false)).toBe("prompts");
    expect(sectionFromParam("advanced", false)).toBe("general");
    expect(sectionFromParam("nonsense", true)).toBe("general");
    expect(settingsHref({ section: "delivery" })).toBe("/review-settings?section=delivery");
    expect(settingsHref({ repo: "acme-api", section: "prompts", agent: "security" }))
      .toBe("/review-settings?repo=acme-api&section=prompts&agent=security");
  });

  it("lists models after filters, at the workspace only", () => {
    expect(sectionsFor(false).indexOf("models")).toBe(sectionsFor(false).indexOf("filters") + 1);
    expect(sectionsFor(true)).not.toContain("models");
    expect(sectionFromParam("models", false)).toBe("models");
    expect(sectionFromParam("models", true)).toBe("general");
    expect(settingsHref({ section: "models" })).toBe("/review-settings?section=models");
  });

  it("forwards the anchors the LLM page used to carry to the Models section", () => {
    expect(modelsAnchorHref("#review-agents")).toBe("/review-settings?section=models#review-agents");
    expect(modelsAnchorHref("review-fallback")).toBe("/review-settings?section=models#review-fallback");
    expect(modelsAnchorHref("#review-reasoning")).toBe("/review-settings?section=models#review-reasoning");
    expect(modelsAnchorHref("#something-else")).toBeNull();
    expect(modelsAnchorHref("")).toBeNull();
  });
});
