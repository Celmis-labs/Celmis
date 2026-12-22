import { describe, expect, it } from "vitest";

import { GUIDE_GROUPS, visibleGuideGroups } from "./scenario-cards";

const keys = (g: ReturnType<typeof visibleGuideGroups>) => g.flatMap((x) => x.cards.map((c) => c.key));

describe("the guide list", () => {
  it("follows the six destinations that hold guides", () => {
    expect(GUIDE_GROUPS.map((g) => g.key)).toEqual(
      ["code", "ask", "review", "factory", "operations", "settings"]);
  });
  it("lists every card once", () => {
    const all = GUIDE_GROUPS.flatMap((g) => g.cards.map((c) => c.key));
    expect(new Set(all).size).toBe(all.length);
    expect(all).toHaveLength(19);
  });
});

describe("visibleGuideGroups", () => {
  it("'start' shows only the first-result cards and drops empty groups", () => {
    const got = visibleGuideGroups(GUIDE_GROUPS, "start", true);
    expect(keys(got)).toContain("auto");
    expect(keys(got)).not.toContain("compliance");
    expect(got.every((g) => g.cards.length > 0)).toBe(true);
  });
  it("'all' shows everything an administrator can open", () => {
    expect(keys(visibleGuideGroups(GUIDE_GROUPS, "all", true))).toHaveLength(19);
  });
  it("hides the cards only an administrator can act on from everybody else", () => {
    const got = keys(visibleGuideGroups(GUIDE_GROUPS, "all", false));
    for (const k of ["engine", "invites", "access", "budget", "policies"]) expect(got).not.toContain(k);
    expect(got).toContain("chats");
  });
  it("shows them while the role is still loading, so a card does not flash away", () => {
    expect(keys(visibleGuideGroups(GUIDE_GROUPS, "all", undefined))).toHaveLength(19);
  });
});
