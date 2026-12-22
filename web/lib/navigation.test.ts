import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

import {
  allEntries, arrangeRow, breadcrumbFor, DESTINATIONS, factoryTab, inSettings, isEntryVisible, locate, matchesEntry,
  type NavAccess, type NavEntry, SETTINGS_GROUPS, SINGLE_TAB_DESTINATIONS,
  tabsFor, UNLISTED_PAGES, visibleDestinations, visibleSettingsGroups,
} from "./navigation";
import { resolveUiV2 } from "./ui-v2";

const WEB = path.resolve(__dirname, "..");
const APP = path.join(WEB, "app", "(app)");

// ─── the classic definitions, read from their source ─────────────────
//
// The classic lists live in two client components that import half the app,
// so they are not imported here: the two literals are cut out of the files
// and evaluated. They are plain object syntax. If either changes shape, the
// first test below fails and says so, before anything is compared with
// nothing.

type ClassicTab = NavEntry;
type ClassicSection = {
  href: string;
  labelKey: string;
  adminOnly?: boolean;
  workspaceAdminOnly?: boolean;
  requiresFeature?: string;
  pages: readonly ClassicTab[];
};

function stripComments(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
}

function cut(source: string, from: string, to: string): string {
  const start = source.indexOf(from);
  if (start < 0) throw new Error(`"${from}" is gone`);
  const end = source.indexOf(to, start);
  if (end < 0) throw new Error(`"${to}" is gone after "${from}"`);
  return source.slice(start + from.length, end);
}

function readClassic(): { tabs: Record<string, readonly ClassicTab[]>; sections: ClassicSection[] } {
  const tabsSource = stripComments(fs.readFileSync(path.join(WEB, "components", "section-tabs.tsx"), "utf8"));
  const tabsLiteral = cut(tabsSource, "export const SECTION_TABS = ", " as const satisfies");
  const tabs = new Function(`return (${tabsLiteral});`)() as Record<string, readonly ClassicTab[]>;

  const shellSource = stripComments(fs.readFileSync(path.join(WEB, "components", "app-shell.tsx"), "utf8"));
  const sectionsLiteral = "[" + cut(shellSource, "const NAV_SECTIONS: NavSection[] = [", "\n];") + "]";
  const sections = new Function(
    "SECTION_TABS",
    `return (${sectionsLiteral.replace(/icon: \w+/g, "icon: null")});`,
  )(tabs) as ClassicSection[];
  return { tabs, sections };
}

const CLASSIC = readClassic();

/** The filter of the classic sidebar (AppShell) and of the classic tab row
 *  (SectionTabs), written out once more so the two shells can be compared. */
function classicVisibleRoutes(access: NavAccess): string[] {
  return CLASSIC.sections
    .filter((s) => (!s.adminOnly || access.isAdmin)
      && (!s.workspaceAdminOnly || access.canManageWorkspace)
      && (!s.requiresFeature || !access.featureOff(s.requiresFeature)))
    .flatMap((s) => s.pages
      .filter((d) => !d.adminOnly || access.isAdmin)
      .filter((d) => !d.superadminOnly || access.isSuperadmin)
      .filter((d) => !d.analyticsOnly || access.canViewAnalytics)
      .filter((d) => !d.editorOnly || access.canEdit)
      .filter((d) => !d.workspaceAdminOnly || access.canManageWorkspace)
      .filter((d) => !d.requiresFeature || !access.featureOff(d.requiresFeature))
      .map((d) => d.href));
}

function v2VisibleRoutes(access: NavAccess): string[] {
  return [
    ...visibleDestinations(access).flatMap((d) => d.tabs.map((tab) => tab.href)),
    ...visibleSettingsGroups(access).flatMap((g) => g.pages.map((page) => page.href)),
  ];
}

const FEATURES = ["codebase", "productivity", "repo_sharing", "software_factory"] as const;

function access(flags: Partial<Omit<NavAccess, "featureOff">> = {}, off: readonly string[] = []): NavAccess {
  return {
    isAdmin: false,
    isSuperadmin: false,
    canViewAnalytics: false,
    canEdit: false,
    canManageWorkspace: false,
    hasFactoryAccess: false,
    ...flags,
    featureOff: (feature) => off.includes(feature),
  };
}

/** The people the product has, as the flags the navigation reads. */
const ROLES: Record<string, NavAccess> = {
  viewer: access(),
  member: access(),
  editor: access({ canEdit: true, canViewAnalytics: true }),
  "workspace admin": access({ canEdit: true, canViewAnalytics: true, canManageWorkspace: true }),
  "workspace owner": access({ canEdit: true, canViewAnalytics: true, canManageWorkspace: true }),
  "global admin": access({ isAdmin: true, canEdit: true, canViewAnalytics: true, canManageWorkspace: true }),
  superadmin: access({ isAdmin: true, isSuperadmin: true, canEdit: true, canViewAnalytics: true, canManageWorkspace: true }),
};

/** Every combination of the five answers and of the three features being
 *  switched off: 256 people, most of whom do not exist, none of whom may see
 *  a different set of pages in the two shells. */
function everyAccess(): { name: string; access: NavAccess }[] {
  const out: { name: string; access: NavAccess }[] = [];
  for (let bits = 0; bits < 32; bits += 1) {
    for (let offBits = 0; offBits < 16; offBits += 1) {
      const off = FEATURES.filter((_, i) => offBits & (1 << i));
      const flags = {
        isAdmin: Boolean(bits & 1),
        isSuperadmin: Boolean(bits & 2),
        canViewAnalytics: Boolean(bits & 4),
        canEdit: Boolean(bits & 8),
        canManageWorkspace: Boolean(bits & 16),
      };
      out.push({ name: `${JSON.stringify(flags)} off=${off.join(",") || "none"}`, access: access(flags, off) });
    }
  }
  return out;
}

const sorted = (list: readonly string[]) => [...list].sort();

// ─── the routes on disk ──────────────────────────────────────────────

type PageRoute = { route: string; file: string };

function pages(dir: string = APP, prefix = ""): PageRoute[] {
  const found: PageRoute[] = [];
  for (const item of fs.readdirSync(dir, { withFileTypes: true })) {
    if (item.isDirectory()) {
      // A dynamic segment becomes a sample value: /claude/[id] is /claude/x.
      const segment = item.name.startsWith("[") ? "x" : item.name;
      found.push(...pages(path.join(dir, item.name), `${prefix}/${segment}`));
    } else if (item.name === "page.tsx") {
      found.push({ route: prefix || "/", file: path.join(dir, item.name) });
    }
  }
  return found.sort((a, b) => a.route.localeCompare(b.route));
}

/** A redirect stub: a server page that imports `redirect`, calls it and draws
 *  nothing. It has a page.tsx and no place in the navigation. Recognised by
 *  what the file does, so no list of old addresses has to be kept in step
 *  (and none is written where the guard against links to them would find
 *  it). */
function isRedirectStub(file: string): boolean {
  const source = stripComments(fs.readFileSync(file, "utf8"));
  return /import \{ redirect \} from "next\/navigation";/.test(source)
    && /\bredirect\(/.test(source.replace(/import [^;]*;/g, ""))
    && !source.includes('"use client"')
    && !/return\s*\(?\s*</.test(source);
}

const PAGES = pages();
const pageRoutes = () => PAGES.map((page) => page.route);
const REDIRECTS = PAGES.filter((page) => isRedirectStub(page.file)).map((page) => page.route);
const isStub = (route: string) => REDIRECTS.includes(route);

describe("the classic definitions are readable", () => {
  it("finds the eleven sections and their tab sets", () => {
    expect(CLASSIC.sections.length).toBeGreaterThanOrEqual(11);
    expect(Object.keys(CLASSIC.tabs).length).toBeGreaterThanOrEqual(11);
    for (const section of CLASSIC.sections) expect(section.pages.length).toBeGreaterThan(0);
  });

  it("finds pages to hold the model to", () => {
    expect(pageRoutes().length).toBeGreaterThan(50);
    expect(REDIRECTS.length).toBeGreaterThan(0);
  });
});

describe("every page has one place", () => {
  it.each(pageRoutes())("%s is in the model exactly once, or is a redirect or an unlisted page", (route) => {
    const places = [
      ...allEntries().filter((entry) => matchesEntry(route, entry)).map((entry) => `entry ${entry.href}`),
      ...UNLISTED_PAGES.filter((entry) => matchesEntry(route, entry)).map((entry) => `unlisted ${entry.href}`),
      ...(isStub(route) ? ["redirect stub"] : []),
    ];
    expect(places, `${route} is claimed by: ${places.join(", ") || "nothing"}`).toHaveLength(1);
  });

  it("names no route twice", () => {
    const hrefs = allEntries().map((entry) => entry.href);
    expect(new Set(hrefs).size).toBe(hrefs.length);
  });

  it("points every entry at a page that exists", () => {
    const routes = new Set(pageRoutes());
    for (const entry of [...allEntries(), ...UNLISTED_PAGES]) {
      const exists = routes.has(entry.href) || [...routes].some((route) => route.startsWith(`${entry.href}/`));
      expect(exists, `${entry.href} has no page.tsx`).toBe(true);
    }
  });

  it("holds exactly the routes the classic navigation holds", () => {
    const classic = CLASSIC.sections.flatMap((s) => s.pages.map((p) => p.href));
    expect(sorted(allEntries().map((e) => e.href))).toEqual(sorted(classic));
  });

  it("matches each route the way the classic tab does", () => {
    const classic = new Map(CLASSIC.sections.flatMap((s) => s.pages.map((p) => [p.href, p] as const)));
    for (const entry of allEntries()) {
      const was = classic.get(entry.href);
      expect(Boolean(entry.exact), entry.href).toBe(Boolean(was?.exact));
      expect(entry.alsoUnder ?? [], entry.href).toEqual(was?.alsoUnder ?? []);
    }
  });

  it("finds the redirect stubs, and they are the old review and key pages", () => {
    // Eight today: the seven old review and key pages, and /settings/models,
    // whose prices and catalogue are tabs of Models and providers now. A
    // number rather than a list of addresses: more is a new redirect somebody
    // should look at, fewer is a stub this test stopped recognising, and
    // either way every page is still held to one place above.
    expect(REDIRECTS).toHaveLength(8);
    expect(REDIRECTS.filter((route) => route.startsWith("/admin/"))).toHaveLength(5);
    for (const route of REDIRECTS) {
      expect(allEntries().some((entry) => matchesEntry(route, entry)), route).toBe(false);
    }
  });

  it("keeps the same unlisted pages as the classic shell", () => {
    const shell = stripComments(fs.readFileSync(path.join(WEB, "components", "app-shell.tsx"), "utf8"));
    const literal = "[" + cut(shell, "const UNLISTED_PAGES: readonly TabDef[] = [", "\n];") + "]";
    const classic = new Function(`return (${literal});`)() as NavEntry[];
    expect(UNLISTED_PAGES.map((p) => [p.href, p.labelKey])).toEqual(classic.map((p) => [p.href, p.labelKey]));
  });
});

describe("nobody sees more or less than in the classic navigation", () => {
  it.each(Object.entries(ROLES))("a %s is offered the same pages", (_name, who) => {
    expect(sorted(v2VisibleRoutes(who))).toEqual(sorted(classicVisibleRoutes(who)));
  });

  it("holds for every combination of roles and switched-off features", () => {
    const people = everyAccess();
    expect(people).toHaveLength(512);
    for (const { name, access: who } of people) {
      expect(sorted(v2VisibleRoutes(who)), name).toEqual(sorted(classicVisibleRoutes(who)));
    }
  });

  it("hides the restricted pages from a member, by name", () => {
    const seen = v2VisibleRoutes(ROLES.member);
    for (const href of [
      "/memories", "/analytics", "/productivity", "/connections", "/admin/usage", "/admin/sharing",
      "/admin/health", "/admin/users", "/admin/access-requests", "/admin/oauth-clients",
      "/admin/mcp-tokens", "/admin/gdpr", "/admin/logs",
    ]) {
      expect(seen, href).not.toContain(href);
    }
  });

  it("shows a workspace admin the bill and the connections, and no instance page", () => {
    const seen = v2VisibleRoutes(ROLES["workspace admin"]);
    expect(seen).toEqual(expect.arrayContaining(["/admin/usage", "/connections", "/admin/sharing", "/productivity"]));
    expect(visibleSettingsGroups(ROLES["workspace admin"]).map((g) => g.group.id)).toEqual(["personal", "workspace"]);
  });

  it("keeps the superadmin pages from a global admin who is not the superadmin", () => {
    const seen = v2VisibleRoutes(ROLES["global admin"]);
    expect(seen).toContain("/admin/health");
    for (const href of ["/admin/users", "/admin/access-requests", "/admin/mcp-tokens"]) {
      expect(seen).not.toContain(href);
    }
  });

  it("hides a feature's pages only when the server says it is off", () => {
    const off = access({ canManageWorkspace: true }, ["codebase", "repo_sharing", "productivity"]);
    const seen = v2VisibleRoutes(off);
    for (const href of ["/codebase", "/codebase/search", "/admin/sharing", "/productivity"]) {
      expect(seen).not.toContain(href);
    }
    expect(isEntryVisible({ href: "/x", labelKey: "x", requiresFeature: "codebase" }, access())).toBe(true);
  });
});

describe("the shape of the model", () => {
  it("has the six product destinations in the approved order, and three settings groups", () => {
    expect(DESTINATIONS.map((d) => d.id)).toEqual(["home", "code", "ask", "review", "factory", "operations"]);
    expect(SETTINGS_GROUPS.map((g) => g.id)).toEqual(["personal", "workspace", "instance"]);
  });

  it("lists the personal pages in the order Account, Appearance, Notifications, Editor access", () => {
    const personal = SETTINGS_GROUPS.find((g) => g.id === "personal");
    expect(personal?.pages.map((page) => page.href)).toEqual([
      "/settings", "/settings/appearance", "/settings/notifications", "/settings/mcp",
    ]);
  });

  it.each(Object.entries(ROLES))("shows a %s every personal page", (_name, who) => {
    const personal = visibleSettingsGroups(who).find(({ group }) => group.id === "personal");
    expect(personal?.pages.map((page) => page.href)).toEqual(
      expect.arrayContaining(["/settings/appearance", "/settings/notifications"]));
  });

  it("has no destination with a single tab, except the documented one", () => {
    for (const destination of DESTINATIONS) {
      const own = destination.tabs.filter((tab) => !tab.factoryOnly && tab.requiresFeature !== "software_factory");
      if (own.length === 1) {
        expect(SINGLE_TAB_DESTINATIONS[destination.id], `${destination.id} has one tab and no reason`).toBeTruthy();
      } else {
        expect(SINGLE_TAB_DESTINATIONS[destination.id], `${destination.id} is no longer a single tab`).toBeUndefined();
      }
    }
    expect(Object.keys(SINGLE_TAB_DESTINATIONS)).toEqual(["factory"]);
  });

  it.each(Object.entries(ROLES))("leaves a %s no destination with a single tab, except the documented one", (_name, who) => {
    for (const { destination, tabs } of visibleDestinations(who)) {
      if (SINGLE_TAB_DESTINATIONS[destination.id]) continue;
      expect(tabs.length, destination.id).toBeGreaterThanOrEqual(2);
    }
  });

  it("shows at most five tabs in a row; the rest are under More", () => {
    for (const destination of DESTINATIONS) {
      expect(destination.tabs.filter((tab) => !tab.more).length, destination.id).toBeLessThanOrEqual(5);
    }
  });

  it("keeps the agent sessions page in Factory, as Sessions", () => {
    const factory = DESTINATIONS.find((d) => d.id === "factory");
    expect(factory?.tabs).toEqual([
      { href: "/claude", labelKey: "nav.sessions" },
      { href: "/factory", labelKey: "nav2.tasks", requiresFeature: "software_factory" },
    ]);
  });

  it("uses a label that exists in the English dictionary for every entry", () => {
    const en = JSON.parse(fs.readFileSync(path.join(WEB, "lib", "i18n", "messages", "en.json"), "utf8")) as Record<string, string>;
    const keys = [
      ...DESTINATIONS.map((d) => d.labelKey),
      ...SETTINGS_GROUPS.map((g) => g.labelKey),
      ...allEntries().map((e) => e.labelKey),
      ...UNLISTED_PAGES.map((e) => e.labelKey),
    ];
    for (const key of keys) expect(en[key], key).toBeTruthy();
  });

  it("says the approved names", () => {
    const en = JSON.parse(fs.readFileSync(path.join(WEB, "lib", "i18n", "messages", "en.json"), "utf8")) as Record<string, string>;
    const label = (href: string) => en[allEntries().find((e) => e.href === href)!.labelKey];
    expect(DESTINATIONS.map((d) => en[d.labelKey])).toEqual(["Home", "Code", "Ask", "Review", "Factory", "Operations"]);
    expect(label("/issues")).toBe("Findings");
    expect(label("/settings/mcp")).toBe("Editor access");
    expect(label("/settings/appearance")).toBe("Appearance and language");
    expect(label("/settings/notifications")).toBe("Notifications to me");
    expect(label("/settings/llm")).toBe("Models and providers");
    expect(label("/connections")).toBe("Connections");
  });
});

describe("Factory is for people who were given it", () => {
  const inbox = factoryTab({ href: "/factory/inbox", labelKey: "nav2.inbox" });

  it("hides a tab added to Factory from whoever holds no grant, whatever else they are", () => {
    expect(inbox.factoryOnly).toBe(true);
    for (const [name, who] of Object.entries(ROLES)) {
      expect(isEntryVisible(inbox, who), name).toBe(false);
    }
  });

  it("shows it to a holder of the grant, with no other role", () => {
    expect(isEntryVisible(inbox, access({ hasFactoryAccess: true }))).toBe(true);
  });

  it("still applies the other flags of such a tab", () => {
    const policies = factoryTab({ href: "/factory/policies", labelKey: "x", workspaceAdminOnly: true });
    expect(isEntryVisible(policies, access({ hasFactoryAccess: true }))).toBe(false);
    expect(isEntryVisible(policies, access({ hasFactoryAccess: true, canManageWorkspace: true }))).toBe(true);
  });

  it("leaves Sessions and Tasks on the rules of the classic row: no grant needed, and the grant changes nothing", () => {
    const factory = DESTINATIONS.find((d) => d.id === "factory")!;
    for (const href of ["/claude", "/factory"]) {
      const tab = factory.tabs.find((entry) => entry.href === href)!;
      expect(tab.factoryOnly, href).toBeUndefined();
      expect(isEntryVisible(tab, ROLES.viewer), href).toBe(true);
    }
    expect(v2VisibleRoutes(access({ hasFactoryAccess: true }))).toEqual(v2VisibleRoutes(access()));
  });

  it("hides Tasks where the server has no factory, leaving Sessions alone", () => {
    const off = access({}, ["software_factory"]);
    const factory = visibleDestinations(off).find(({ destination }) => destination.id === "factory")!;
    expect(factory.tabs.map((tab) => tab.href)).toEqual(["/claude"]);
  });

  it("gives the task list and the task and run pages under it to the Tasks tab", () => {
    for (const route of ["/factory", "/factory/abc", "/factory/runs/abc"]) {
      const where = locate(route);
      expect(where?.kind === "destination" && where.destination.id, route).toBe("factory");
    }
  });

  it("marks nothing outside Factory with the grant", () => {
    for (const destination of DESTINATIONS) {
      if (destination.id === "factory") continue;
      for (const tab of destination.tabs) expect(tab.factoryOnly, tab.href).toBeUndefined();
    }
    for (const page of SETTINGS_GROUPS.flatMap((g) => [...g.pages])) expect(page.factoryOnly, page.href).toBeUndefined();
  });
});

describe("where a route is", () => {
  it("matches like the classic tab row", () => {
    const packs = { href: "/codebase", exact: true, alsoUnder: ["/codebase/packs"] };
    expect(matchesEntry("/codebase", packs)).toBe(true);
    expect(matchesEntry("/codebase/packs/abc", packs)).toBe(true);
    expect(matchesEntry("/codebase/search", packs)).toBe(false);
    expect(matchesEntry("/codebase/packsX", packs)).toBe(false);
    expect(matchesEntry("/admin/access-requests", { href: "/admin/access" })).toBe(false);
    expect(matchesEntry("/claude/abc", { href: "/claude" })).toBe(true);
  });

  it("puts search under Code and the session page under Factory", () => {
    const search = locate("/search");
    expect(search?.kind === "destination" && search.destination.id).toBe("code");
    const session = locate("/claude/abc");
    expect(session?.kind === "destination" && session.destination.id).toBe("factory");
  });

  it("knows the settings context", () => {
    for (const route of [
      "/settings", "/settings/appearance", "/settings/notifications", "/settings/llm", "/connections",
      "/review-settings", "/admin/workspaces", "/admin/health",
    ]) {
      expect(inSettings(route), route).toBe(true);
    }
    for (const route of ["/dashboard", "/admin/usage", "/admin/jobs", "/admin/intel", "/codebase/join/abc", "/nowhere"]) {
      expect(inSettings(route), route).toBe(false);
    }
  });

  it("draws the tab row of the destination, filtered, and none inside Settings", () => {
    expect(tabsFor("/chats", ROLES.member).map((tab) => tab.href)).toEqual(["/projects", "/chats"]);
    // Audit log and Usage are both locked for a member, so neither is offered.
    expect(tabsFor("/alerts", ROLES.member).map((tab) => tab.href)).toEqual(["/alerts", "/admin/jobs"]);
    expect(tabsFor("/alerts", ROLES["workspace admin"]).map((tab) => tab.href)).toEqual(
      expect.arrayContaining(["/admin/audit", "/admin/usage"]));
    expect(tabsFor("/settings/llm", ROLES.superadmin)).toEqual([]);
    expect(tabsFor("/automation", ROLES.superadmin)).toEqual([]);
  });

  it("names the place in the breadcrumb", () => {
    expect(breadcrumbFor("/issues")).toEqual(["nav2.review", "nav2.findings"]);
    expect(breadcrumbFor("/projects/7/chats/9")).toEqual(["nav2.ask", "nav.projects"]);
    expect(breadcrumbFor("/settings/mcp")).toEqual(["nav.settings", "nav2.personal", "nav2.editorAccess"]);
    expect(breadcrumbFor("/settings/appearance")).toEqual(["nav.settings", "nav2.personal", "settings.appearance.title"]);
    expect(breadcrumbFor("/settings/notifications")).toEqual(["nav.settings", "nav2.personal", "settings.notifications.title"]);
    expect(breadcrumbFor("/admin/logs")).toEqual(["nav.settings", "nav2.instance", "nav.logs"]);
    expect(breadcrumbFor("/automation")).toEqual(["nav.automation"]);
    expect(breadcrumbFor("/nowhere")).toEqual([]);
  });

  it("names Insights on its Delivery view, which is the Productivity page", () => {
    expect(breadcrumbFor("/productivity")).toEqual(["nav2.review", "nav2.insights"]);
    expect(breadcrumbFor("/analytics")).toEqual(["nav2.review", "nav2.insights"]);
  });

  it("calls /admin/compliance what its page calls itself: Blocking checks", () => {
    // The page's title and its kind tab are admin.reviewRules.kind.checks
    // (rules-frame.tsx); the breadcrumb and the Review tab said "Compliance".
    const name = "admin.reviewRules.kind.checks";
    expect(breadcrumbFor("/admin/compliance")).toEqual(["nav2.review", name]);
    expect(CLASSIC.tabs.review.find((tab) => tab.href === "/admin/compliance")?.labelKey).toBe(name);
    const frame = fs.readFileSync(
      path.join(APP, "admin", "review-rules", "_components", "rules-frame.tsx"), "utf8");
    expect(frame).toContain('checks: "/admin/compliance"');
    expect(frame).toContain("title={t(`admin.reviewRules.kind.${current}`)}");
  });
});

describe("the tab row", () => {
  const admin = ROLES["workspace admin"];

  it("lights Insights on the Delivery view and leaves Productivity out of More", () => {
    const row = arrangeRow("/productivity", tabsFor("/productivity", admin));
    expect(row.active).toBe("/analytics");
    expect(row.primary.map((tab) => tab.href)).toContain("/analytics");
    expect(row.more.map((tab) => tab.href)).not.toContain("/productivity");
    expect(row.more.map((tab) => tab.href)).toContain("/admin/compliance");
  });

  it("lights Productivity itself when the Insights tab is not in the row", () => {
    const tabs = tabsFor("/productivity", admin).filter((tab) => tab.href !== "/analytics");
    const row = arrangeRow("/productivity", tabs);
    expect(row.active).toBe("/productivity");
    expect(row.more.map((tab) => tab.href)).toContain("/productivity");
  });

  it("lights one tab, the one the route belongs to, and none for a route outside the row", () => {
    const tabs = tabsFor("/issues", admin);
    expect(arrangeRow("/issues/42", tabs).active).toBe("/issues");
    expect(arrangeRow("/admin/compliance", tabs).active).toBe("/admin/compliance");
    expect(arrangeRow("/nowhere", tabs).active).toBeUndefined();
  });
});

describe("the switch", () => {
  it("is off unless the person or the build turned it on", () => {
    expect(resolveUiV2(undefined, false)).toBe(false);
    expect(resolveUiV2("garbage", false)).toBe(false);
    expect(resolveUiV2("on", false)).toBe(true);
  });

  it("lets a person's choice win over the build, in both directions", () => {
    expect(resolveUiV2(undefined, true)).toBe(true);
    expect(resolveUiV2("off", true)).toBe(false);
    expect(resolveUiV2("on", true)).toBe(true);
  });
});
