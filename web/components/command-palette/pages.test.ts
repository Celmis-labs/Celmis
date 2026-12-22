import { readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

import { SECTION_TABS, type TabDef } from "@/components/section-tabs";
import en from "@/lib/i18n/messages/en.json";

import { DESTINATIONS, SETTINGS_GROUPS, visibleDestinations, visibleSettingsGroups } from "@/lib/navigation";

import {
  mayOpen, pageEntries, pageEntriesV2, paletteHint, PALETTE_SECTIONS, type PaletteAccess, type PaletteSection,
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

describe("pageEntriesV2, under the new navigation's names", () => {
  const hrefsV2 = (access: PaletteAccess) => pageEntriesV2(access).map((e) => e.href);
  const navAccess = (a: PaletteAccess) => ({
    isAdmin: a.isAdmin, isSuperadmin: a.isSuperadmin, canViewAnalytics: a.canAnalytics,
    canEdit: a.canEditor, canManageWorkspace: a.canManage, hasFactoryAccess: false,
    featureOff: a.featureOff,
  });

  it("groups pages under the destinations and the Settings entry", () => {
    const sections = [...new Set(pageEntriesV2(everything).map((e) => e.sectionLabelKey))];
    expect(sections).toEqual([
      "nav2.home", "nav2.code", "nav2.ask", "nav2.review", "nav2.factory", "nav2.operations",
      "nav.settings",
    ]);
    expect(sections.slice(0, 6)).toEqual(DESTINATIONS.map((d) => d.labelKey));
  });

  it("uses the tab labels of the model, and the group of a Settings page", () => {
    const entries = pageEntriesV2(everything);
    expect(entries.find((e) => e.href === "/reviews")).toMatchObject({
      labelKey: "nav2.runs", sectionLabelKey: "nav2.review",
    });
    expect(entries.find((e) => e.href === "/admin/health")).toMatchObject({
      labelKey: "nav.health", sectionLabelKey: "nav.settings", groupLabelKey: "nav2.instance",
    });
    expect(entries.find((e) => e.href === "/settings/llm")?.groupLabelKey).toBe("nav2.workspace");
    expect(entries.find((e) => e.href === "/settings/appearance")).toMatchObject({
      labelKey: "settings.appearance.title", sectionLabelKey: "nav.settings", groupLabelKey: "nav2.personal",
    });
    expect(hrefsV2(nobody)).toEqual(expect.arrayContaining(["/settings/appearance", "/settings/notifications"]));
    expect(entries.find((e) => e.href === "/reviews")?.groupLabelKey).toBeUndefined();
  });

  it("makes the first visible tab of each destination its landing, and Settings opens on Account", () => {
    const landing = pageEntriesV2(everything).filter((e) => e.landing);
    expect(landing.map((e) => e.href)).toEqual(
      [...DESTINATIONS.map((d) => d.tabs[0].href), "/settings"]);
  });

  it.each([
    ["nobody", nobody],
    ["owner", as({ canManage: true, canEditor: true, canAnalytics: true })],
    ["admin", as({ isAdmin: true, canManage: true, canEditor: true, canAnalytics: true })],
    ["everything", everything],
    ["codebase off", as({ featureOff: (f) => f === "codebase" })],
    ["factory off", as({ featureOff: (f) => f === "software_factory" })],
  ])("offers %s exactly the routes the new navigation shows", (_name, access) => {
    const n = navAccess(access);
    const shown = [
      ...visibleDestinations(n).flatMap((d) => d.tabs),
      ...visibleSettingsGroups(n).flatMap((g) => g.pages),
    ].map((e) => e.href);
    expect(hrefsV2(access).sort()).toEqual([...new Set(shown)].sort());
  });

  it("offers Tasks wherever the server has the factory, and hides what the member's role hides", () => {
    expect(hrefsV2(everything)).toContain("/factory");
    const noFactory = as({ featureOff: (f) => f === "software_factory" });
    expect(hrefsV2(noFactory)).not.toContain("/factory");
    expect(hrefsV2(noFactory)).toContain("/claude");
    expect(hrefsV2(nobody)).toContain("/factory");
    expect(hrefsV2(nobody)).not.toContain("/admin/usage");
    expect(hrefsV2(nobody)).not.toContain("/admin/health");
    expect(hrefsV2(nobody)).toContain("/claude");
  });

  it("lists no route twice and has an English name for every label", () => {
    const entries = pageEntriesV2(everything);
    expect(new Set(entries.map((e) => e.href)).size).toBe(entries.length);
    for (const e of entries) {
      for (const key of [e.labelKey, e.sectionLabelKey, e.groupLabelKey]) {
        if (key) expect(words[key], key).toBeTruthy();
      }
    }
    expect(SETTINGS_GROUPS.length).toBe(3);
  });
});

describe("paletteHint", () => {
  it("says the section, with the group after it, and nothing that repeats the name", () => {
    expect(paletteHint("Review", undefined, "Runs")).toBe("Review");
    expect(paletteHint("Settings", "Workspace", "Models")).toBe("Settings · Workspace");
    expect(paletteHint("Factory", undefined, "Factory")).toBeUndefined();
  });
});

describe("the palette's names are written in every language", () => {
  const locales = ["cs", "de", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "ro", "sk", "tr", "uk", "zh"];
  it("translates the Codebase section's name", () => {
    for (const l of locales) {
      const text = readFileSync(path.resolve(__dirname, `../../lib/i18n/messages/${l}.json`), "utf8");
      const data = JSON.parse(text) as Record<string, string>;
      expect(data["nav.codebase"], l).not.toBe("Codebase");
    }
  });
});

describe("the Audit log in the palette", () => {
  // Ctrl+K offered a member and an editor /admin/audit, a page that is
  // locked for them, while the tab row had stopped offering it.
  const member = nobody;
  const editor = as({ canEditor: true });
  const owner = as({ canManage: true, canEditor: true });

  it("is not offered to a member or an editor, in either navigation", () => {
    for (const who of [member, editor]) {
      expect(pageEntries(who).map((e) => e.href)).not.toContain("/admin/audit");
      expect(pageEntriesV2(who).map((e) => e.href)).not.toContain("/admin/audit");
    }
  });

  it("is offered to whoever can manage the workspace, like Usage and cost", () => {
    for (const list of [pageEntries(owner), pageEntriesV2(owner)]) {
      const seen = list.map((e) => e.href);
      expect(seen).toContain("/admin/audit");
      expect(seen).toContain("/admin/usage");
    }
  });
});
