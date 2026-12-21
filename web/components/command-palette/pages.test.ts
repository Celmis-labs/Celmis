import { readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

import { SECTION_TABS, type TabDef } from "@/components/section-tabs";
import en from "@/lib/i18n/messages/en.json";

import {
  mayOpen, pageEntries, PALETTE_SECTIONS, type PaletteAccess, type PaletteSection,
} from "./pages";

const words = en as Record<string, string>;

const nobody: PaletteAccess = {
  isAdmin: false, isSuperadmin: false, canAnalytics: false, canEditor: false, canManage: false,
  featureOff: () => false,
};
const as = (over: Partial<PaletteAccess>): PaletteAccess => ({ ...nobody, ...over });
const everything = as({
  isAdmin: true, isSuperadmin: true, canAnalytics: true, canEditor: true, canManage: true,
});
const hrefs = (access: PaletteAccess) => pageEntries(access).map((e) => e.href);

describe("mayOpen", () => {
  it("lets everybody through an empty gate", () => {
    expect(mayOpen({}, nobody)).toBe(true);
  });

  it.each([
    ["adminOnly", "isAdmin"],
    ["superadminOnly", "isSuperadmin"],
    ["analyticsOnly", "canAnalytics"],
    ["editorOnly", "canEditor"],
    ["workspaceAdminOnly", "canManage"],
  ] as const)("opens %s only with %s", (flag, right) => {
    expect(mayOpen({ [flag]: true }, nobody)).toBe(false);
    expect(mayOpen({ [flag]: true }, as({ [right]: true }))).toBe(true);
    // No other right stands in for the one asked for.
    const others = { ...everything, [right]: false };
    expect(mayOpen({ [flag]: true }, others)).toBe(false);
  });

  it("hides a feature only when the server says it is off", () => {
    const off = as({ featureOff: (f) => f === "codebase" });
    expect(mayOpen({ requiresFeature: "codebase" }, off)).toBe(false);
    expect(mayOpen({ requiresFeature: "codebase" }, nobody)).toBe(true);
    expect(mayOpen({ requiresFeature: "productivity" }, off)).toBe(true);
  });

  it("needs every flag of a gate to pass, not one of them", () => {
    const gate = { workspaceAdminOnly: true, requiresFeature: "productivity" };
    const off = (f: string) => f === "productivity";
    expect(mayOpen(gate, as({ canManage: true }))).toBe(true);
    expect(mayOpen(gate, as({ canManage: true, featureOff: off }))).toBe(false);
    expect(mayOpen(gate, as({ featureOff: () => false }))).toBe(false);
  });
});

describe("pageEntries, on the real navigation", () => {
  it("offers a member no page behind a role", () => {
    const seen = hrefs(nobody);
    for (const hidden of [
      "/admin/health", "/admin/gdpr", "/admin/oauth-clients",          // Administration (section gate)
      "/admin/users", "/admin/access-requests", "/admin/mcp-tokens",   // superadmin tabs
      "/admin/usage",                                                  // whoever pays
      "/admin/logs",                                                   // global admin tab
      "/memories", "/analytics", "/productivity",                      // editor, analytics, WS admin
      "/connections", "/admin/sharing",                                // WS admin tabs
    ]) {
      expect(seen, hidden).not.toContain(hidden);
    }
    for (const open of ["/dashboard", "/repositories", "/reviews", "/pull-requests", "/settings",
      "/admin/workspaces", "/admin/jobs", "/codebase"]) {
      expect(seen, open).toContain(open);
    }
  });

  it("hides the whole Administration section from a workspace owner who is not a global admin", () => {
    const owner = hrefs(as({ canManage: true, canEditor: true, canAnalytics: true }));
    expect(owner).toContain("/admin/usage");
    expect(owner).toContain("/connections");
    expect(owner).toContain("/memories");
    expect(owner).toContain("/analytics");
    expect(owner).not.toContain("/admin/health");
    expect(owner).not.toContain("/admin/gdpr");
    expect(owner).not.toContain("/admin/logs");
    expect(owner).not.toContain("/admin/users");
  });

  it("shows a global admin the admin pages but not the superadmin ones", () => {
    const admin = hrefs(as({ isAdmin: true, canManage: true, canEditor: true, canAnalytics: true }));
    expect(admin).toContain("/admin/health");
    expect(admin).toContain("/admin/logs");
    expect(admin).not.toContain("/admin/users");
    expect(admin).not.toContain("/admin/mcp-tokens");
    expect(hrefs(everything)).toContain("/admin/users");
  });

  it("drops a section the installation does not mount", () => {
    const off = as({ featureOff: (f) => f === "codebase" });
    expect(hrefs(off).filter((h) => h.startsWith("/codebase"))).toEqual([]);
    expect(hrefs(nobody)).toContain("/codebase/search");
  });

  it("offers every tab of every section to somebody who may see all of it", () => {
    const all = Object.values(SECTION_TABS).flat().map((tab) => tab.href);
    expect(hrefs(everything).sort()).toEqual([...new Set(all)].sort());
  });

  it("lists no route twice", () => {
    const seen = hrefs(everything);
    expect(new Set(seen).size).toBe(seen.length);
  });

  it("marks exactly one landing page per visible section, the first tab the person may see", () => {
    const landing = pageEntries(everything).filter((e) => e.landing);
    expect(landing.map((e) => e.sectionLabelKey)).toEqual(PALETTE_SECTIONS.map((s) => s.labelKey));
    expect(landing.map((e) => e.href)).toEqual([
      "/dashboard", "/repositories", "/reviews", "/projects", "/claude", "/alerts", "/admin/usage",
      "/admin/workspaces", "/codebase", "/settings", "/admin/health",
    ]);
  });

  it("has an English name for every page and every section", () => {
    for (const e of pageEntries(everything)) {
      expect(words[e.labelKey], e.labelKey).toBeTruthy();
      expect(words[e.sectionLabelKey], e.sectionLabelKey).toBeTruthy();
    }
  });
});

describe("pageEntries, on a made-up navigation", () => {
  const sections: PaletteSection[] = [
    { key: "dashboard", labelKey: "s.one" },
    { key: "admin", labelKey: "s.two", adminOnly: true },
  ];
  const tabs: Record<string, readonly TabDef[]> = {
    dashboard: [
      { href: "/secret", labelKey: "p.secret", superadminOnly: true },
      { href: "/a", labelKey: "p.a" },
      { href: "/b", labelKey: "p.b" },
    ],
    admin: [
      { href: "/a", labelKey: "p.again" },
      { href: "/c", labelKey: "p.c" },
    ],
  };

  it("makes the first VISIBLE tab the landing page, not the first listed", () => {
    const entries = pageEntries(nobody, sections, tabs);
    expect(entries).toEqual([
      { href: "/a", labelKey: "p.a", sectionLabelKey: "s.one", landing: true },
      { href: "/b", labelKey: "p.b", sectionLabelKey: "s.one", landing: false },
    ]);
  });

  it("keeps the first section's name for a route two sections list", () => {
    const entries = pageEntries(as({ isAdmin: true }), sections, tabs);
    expect(entries.map((e) => [e.href, e.sectionLabelKey, e.landing])).toEqual([
      ["/a", "s.one", true], ["/b", "s.one", false], ["/c", "s.two", true],
    ]);
  });
});

/**
 * `PALETTE_SECTIONS` repeats, per section, the name and the gate the sidebar
 * gives it, because `NAV_SECTIONS` in app-shell.tsx is not exported. This
 * reads that file and compares, so a section renamed, added, re-gated or
 * reordered there fails here.
 *
 * Comments are removed first: the block is mostly prose, and the prose quotes
 * routes and flags that are not the code's.
 */
describe("PALETTE_SECTIONS against the sidebar's NAV_SECTIONS", () => {
  const source = readFileSync(path.resolve(__dirname, "../app-shell.tsx"), "utf8");
  const start = source.indexOf("const NAV_SECTIONS: NavSection[] = [");
  const end = source.indexOf("\n];", start);
  const block = source.slice(start, end)
    .split("\n").filter((line) => !/^\s*\/\//.test(line)).join("\n");
  const entries = [...block.matchAll(/\{[^{}]*?pages:\s*SECTION_TABS\.(\w+)[^{}]*?\}/g)].map((m) => {
    const text = m[0];
    const str = (name: string) => new RegExp(`\\b${name}:\\s*"([^"]+)"`).exec(text)?.[1];
    const flag = (name: string) => new RegExp(`\\b${name}:\\s*true\\b`).test(text) || undefined;
    return {
      key: m[1],
      href: str("href"),
      labelKey: str("labelKey"),
      adminOnly: flag("adminOnly"),
      workspaceAdminOnly: flag("workspaceAdminOnly"),
      requiresFeature: str("requiresFeature"),
    };
  });

  it("finds the sidebar's sections at all", () => {
    // Guards the guard: a block that moved or changed shape parses to nothing,
    // and an empty comparison would pass.
    expect(start).toBeGreaterThan(0);
    expect(end).toBeGreaterThan(start);
    expect(entries.length).toBeGreaterThanOrEqual(11);
    expect(block.match(/\bhref:/g)?.length).toBe(entries.length);
  });

  it("has the same sections, in the same order, with the same names and gates", () => {
    const mine = PALETTE_SECTIONS.map((s) => ({
      key: s.key,
      labelKey: s.labelKey,
      adminOnly: s.adminOnly,
      workspaceAdminOnly: s.workspaceAdminOnly,
      requiresFeature: s.requiresFeature,
    }));
    const theirs = entries.map((e) => ({
      key: e.key,
      labelKey: e.labelKey,
      adminOnly: e.adminOnly,
      workspaceAdminOnly: e.workspaceAdminOnly,
      requiresFeature: e.requiresFeature,
    }));
    expect(mine).toEqual(theirs);
  });

  it("uses no gate on a section that the sidebar does not know", () => {
    // The sidebar filters on these three flags only. A fourth one appearing
    // in NavSection means this copy needs it too.
    const type = source.slice(source.indexOf("type NavSection = {"), start);
    const fields = [...type.matchAll(/^\s{2}(\w+)\??:/gm)].map((m) => m[1]);
    expect(fields.sort()).toEqual(
      ["adminOnly", "href", "icon", "labelKey", "pages", "requiresFeature", "workspaceAdminOnly"]);
  });

  it("lands each section where the sidebar entry leads, for somebody who sees every tab", () => {
    const landing = pageEntries(everything).filter((e) => e.landing).map((e) => e.href);
    expect(landing).toEqual(entries.map((e) => e.href));
  });
});
