/**
 * The navigation model of the new shell: seven destinations and one settings
 * context.
 *
 * Six destinations hold the product (Home, Code, Ask, Review, Factory,
 * Operations) and the seventh, Settings, opens its own sidebar in three
 * groups (Personal, Workspace, Instance). Every entry points at a route that
 * exists today: no URL moved for this model, only the place a link appears and
 * the row it is grouped in. `components/app-shell-v2.tsx` draws it; the
 * classic shell keeps `NAV_SECTIONS` and `SECTION_TABS` and reads nothing
 * from here.
 *
 * ADDING A TAB IS ONE LINE: an object in the `tabs` array of its destination
 * (or in the `pages` of a settings group). The sidebar, the tab row, the
 * active state and the breadcrumb all follow from that line. A new page.tsx
 * with no line here fails `navigation.test.ts`, which holds this file to the
 * routes on disk.
 *
 * WHO SEES WHAT did not change. An entry carries the same flags the classic
 * definitions use, with the flags of the classic sidebar section folded into
 * each of its pages (Administration was `adminOnly` as a section, so every
 * page that came from it says `adminOnly` here). `navigation.test.ts` reads
 * the classic lists and checks, for every combination of roles and switched
 * off features, that the two shells offer exactly the same routes.
 *
 * A plain module, no "use client" and no React: the model is data, the shell
 * maps a destination to its icon, and a test can import this file in Node.
 */

export type NavEntry = {
  href: string;
  labelKey: string;
  /** Match the path exactly: for a parent like /settings whose sub-routes
   *  (/settings/llm) are entries of their own. */
  exact?: boolean;
  /** Routes outside `href` that still belong to this entry (a detail page
   *  with no entry of its own). Prefix-matched, like `href`. */
  alsoUnder?: readonly string[];
  /** Global admins only (session.isAdmin). */
  adminOnly?: boolean;
  /** The superadmin only (the env master account). */
  superadminOnly?: boolean;
  /** People who may read review analytics, on an installation licensed for
   *  it (useCanViewAnalytics and the `review_analytics` capability). */
  analyticsOnly?: boolean;
  /** Owner, admin or editor of the active workspace, or a global admin. */
  editorOnly?: boolean;
  /** Owner or admin of the active workspace, or a global admin. */
  workspaceAdminOnly?: boolean;
  /** Hidden when /api/capabilities explicitly reports this feature off. */
  requiresFeature?: string;
  /** Only for people who hold a Software Factory grant in the active
   *  workspace (`NavAccess.hasFactoryAccess`). For the tabs Factory gains;
   *  the Sessions page that is there today keeps the rules it has. */
  factoryOnly?: boolean;
  /** Listed under the "More" menu at the end of the tab row. */
  more?: boolean;
  /** The href of the tab that stands for this page: a page that became a
   *  view of another one. Where that tab is in the row it is the one lit, the
   *  breadcrumb names it, and this entry leaves the row (the page switches
   *  views itself). Where it is not (hidden from this person), this entry
   *  stays and lights itself. */
  shownAs?: string;
};

export type DestinationId = "home" | "code" | "ask" | "review" | "factory" | "operations";

export type Destination = {
  id: DestinationId;
  labelKey: string;
  tabs: readonly NavEntry[];
};

export type SettingsGroupId = "personal" | "workspace" | "instance";

export type SettingsGroup = {
  id: SettingsGroupId;
  labelKey: string;
  pages: readonly NavEntry[];
};

/** What the filter needs to know about the signed-in person and the build.
 *  The shell fills it from the same hooks the classic tab row uses. */
export type NavAccess = {
  isAdmin: boolean;
  isSuperadmin: boolean;
  canViewAnalytics: boolean;
  canEdit: boolean;
  canManageWorkspace: boolean;
  /** May use the Software Factory in the active workspace: a grant from the
   *  superadmin or the workspace owner, or being one of them. The shell reads
   *  it from the status document's `has_access` (`useFactoryAccess` in
   *  lib/use-nav-access.ts), asked only while a `factoryOnly` tab exists and
   *  the server reports the factory available; anything short of an explicit
   *  true is false. The command palette passes `false`. */
  hasFactoryAccess: boolean;
  /** True only when the server explicitly reports the feature unavailable. */
  featureOff: (feature: string) => boolean;
};

export const DESTINATIONS: readonly Destination[] = [
  {
    id: "home",
    labelKey: "nav2.home",
    tabs: [
      { href: "/dashboard", labelKey: "nav2.overview", exact: true },
      { href: "/onboarding", labelKey: "nav.onboarding" },
      { href: "/capabilities", labelKey: "capabilities.title" },
    ],
  },
  {
    id: "code",
    labelKey: "nav2.code",
    tabs: [
      { href: "/repositories", labelKey: "nav.repositories" },
      { href: "/search", labelKey: "nav.search" },
      { href: "/docs", labelKey: "docs.title" },
      { href: "/dependencies", labelKey: "nav.dependencies" },
      { href: "/admin/intel", labelKey: "nav2.architecture" },
      // Knowledge packs come here from their own sidebar section. The approved
      // row has five tabs and no name for these two, so they sit under "More"
      // until the structure names them.
      { href: "/codebase", labelKey: "codebase.tab.packs", exact: true, alsoUnder: ["/codebase/packs"], requiresFeature: "codebase", more: true },
      { href: "/codebase/search", labelKey: "nav2.packSearch", requiresFeature: "codebase", more: true },
    ],
  },
  {
    id: "ask",
    labelKey: "nav2.ask",
    tabs: [
      { href: "/projects", labelKey: "nav.projects" },
      { href: "/chats", labelKey: "nav.chats" },
    ],
  },
  {
    id: "review",
    labelKey: "nav2.review",
    tabs: [
      { href: "/reviews", labelKey: "nav2.runs" },
      { href: "/pull-requests", labelKey: "prs.navLabel" },
      { href: "/issues", labelKey: "nav2.findings" },
      { href: "/admin/review-rules", labelKey: "nav2.rules" },
      { href: "/analytics", labelKey: "nav2.insights", analyticsOnly: true },
      // The structure merges these four into the tabs above (Memories into
      // Rules, Productivity into Insights, Compliance and Deprecations into
      // filters of Findings). The pages are still separate, so each keeps a
      // way in under "More" until its merge lands. Productivity's has: it is
      // the Delivery view of Insights, so the Insights tab stands for it.
      { href: "/memories", labelKey: "nav.memories", editorOnly: true, more: true },
      { href: "/productivity", labelKey: "productivity.navLabel", workspaceAdminOnly: true, requiresFeature: "productivity", more: true, shownAs: "/analytics" },
      { href: "/admin/compliance", labelKey: "admin.reviewRules.kind.checks", more: true },
      { href: "/admin/deprecations", labelKey: "nav.deprecations", more: true },
    ],
  },
  {
    id: "factory",
    labelKey: "nav2.factory",
    // Tasks is the task list, with its task and run pages under it. It is
    // shown wherever the server has the factory, as the classic row shows it
    // beside Sessions: a member without a licence or access opens a page that
    // says what the factory is and whom to ask (design §7.2a). Inbox, for
    // holders of the grant only, is added through `factoryTab`. Sessions is
    // the page every member opens today and keeps exactly that rule.
    // Sessions stays first, so Factory still opens on the page every member
    // had there (the classic Agent section opens on it too); Tasks follows.
    tabs: [
      { href: "/claude", labelKey: "nav.sessions" },
      { href: "/factory", labelKey: "nav2.tasks", requiresFeature: "software_factory" },
    ],
  },
  {
    id: "operations",
    labelKey: "nav2.operations",
    tabs: [
      { href: "/alerts", labelKey: "nav2.alerts" },
      { href: "/admin/jobs", labelKey: "nav2.jobs" },
      // Like Usage: the page is locked for anyone who cannot manage the workspace.
      { href: "/admin/audit", labelKey: "nav.audit", workspaceAdminOnly: true },
      { href: "/admin/usage", labelKey: "nav2.usage", workspaceAdminOnly: true },
    ],
  },
];

/** A tab of Factory that needs the Software Factory grant: the form every
 *  tab added to that destination takes.
 *
 *      factoryTab({ href: "/factory/inbox", labelKey: "nav2.inbox" }),
 */
export function factoryTab(entry: Omit<NavEntry, "factoryOnly">): NavEntry {
  return { ...entry, factoryOnly: true };
}

/** Destinations allowed to show a single tab (their tabs without the
 *  factory's own), and why. Everything else has
 *  two or more: a row with one tab is a heading drawn twice. */
export const SINGLE_TAB_DESTINATIONS: Partial<Record<DestinationId, string>> = {
  factory: "Shows only the agent sessions page where the server has no factory.",
};

export const SETTINGS_LABEL_KEY = "nav.settings";

export const SETTINGS_GROUPS: readonly SettingsGroup[] = [
  {
    id: "personal",
    labelKey: "nav2.personal",
    pages: [
      { href: "/settings", labelKey: "nav.account", exact: true },
      { href: "/settings/appearance", labelKey: "settings.appearance.title" },
      { href: "/settings/notifications", labelKey: "settings.notifications.title" },
      { href: "/settings/mcp", labelKey: "nav2.editorAccess" },
    ],
  },
  {
    // Not every page here is for workspace administrators only: the classic
    // navigation shows Workspaces, Teams, Code access, the model pages, Review
    // settings and Notification channels to every member, and the API decides
    // what each may change. The flags below are the classic ones, unchanged.
    id: "workspace",
    labelKey: "nav2.workspace",
    pages: [
      { href: "/admin/workspaces", labelKey: "nav.workspaces" },
      { href: "/admin/teams", labelKey: "nav.teams" },
      { href: "/admin/access", labelKey: "nav.access" },
      { href: "/admin/sharing", labelKey: "nav.sharing", workspaceAdminOnly: true, requiresFeature: "repo_sharing" },
      { href: "/connections", labelKey: "nav2.connections", workspaceAdminOnly: true },
      { href: "/settings/llm", labelKey: "nav2.models" },
      { href: "/review-settings", labelKey: "nav2.reviewSettings" },
      { href: "/admin/notifications", labelKey: "nav.notifications" },
    ],
  },
  {
    id: "instance",
    labelKey: "nav2.instance",
    pages: [
      { href: "/admin/health", labelKey: "nav.health", adminOnly: true },
      { href: "/admin/users", labelKey: "nav.users", adminOnly: true, superadminOnly: true },
      { href: "/admin/access-requests", labelKey: "nav.accessRequests", adminOnly: true, superadminOnly: true },
      { href: "/admin/oauth-clients", labelKey: "nav.oauthClients", adminOnly: true },
      { href: "/admin/mcp-tokens", labelKey: "nav2.editorTokens", adminOnly: true, superadminOnly: true },
      { href: "/admin/gdpr", labelKey: "nav2.dataRequests", adminOnly: true },
      { href: "/admin/logs", labelKey: "nav.logs", adminOnly: true },
    ],
  },
];

/** Pages reached on purpose without an entry in the navigation, still named
 *  by the breadcrumb. The same three the classic shell lists. */
export const UNLISTED_PAGES: readonly NavEntry[] = [
  { href: "/automation", labelKey: "nav.automation" },
  { href: "/access-request", labelKey: "nav.accessRequest" },
  { href: "/codebase/join", labelKey: "codebase.join.crumb" },
  { href: "/ui-kit", labelKey: "uiKit.crumb" },
];

/** Does this route belong to the entry? The rule of `matchesTab` in
 *  components/section-tabs.tsx, kept equal to it by navigation.test.ts. */
export function matchesEntry(
  pathname: string,
  entry: Pick<NavEntry, "href" | "exact" | "alsoUnder">,
): boolean {
  const under = (base: string) => pathname === base || pathname.startsWith(`${base}/`);
  return (entry.exact ? pathname === entry.href : under(entry.href))
    || (entry.alsoUnder ?? []).some(under);
}

/** May this person be shown the entry? Every flag has to hold. */
export function isEntryVisible(entry: NavEntry, access: NavAccess): boolean {
  return (!entry.adminOnly || access.isAdmin)
    && (!entry.superadminOnly || access.isSuperadmin)
    && (!entry.analyticsOnly || access.canViewAnalytics)
    && (!entry.editorOnly || access.canEdit)
    && (!entry.workspaceAdminOnly || access.canManageWorkspace)
    && (!entry.factoryOnly || access.hasFactoryAccess)
    && (!entry.requiresFeature || !access.featureOff(entry.requiresFeature));
}

export function visibleEntries(entries: readonly NavEntry[], access: NavAccess): NavEntry[] {
  return entries.filter((entry) => isEntryVisible(entry, access));
}

/** The destinations this person can open, each with the tabs they can open.
 *  One with nothing left is not shown at all. */
export function visibleDestinations(
  access: NavAccess,
): { destination: Destination; tabs: NavEntry[] }[] {
  return DESTINATIONS
    .map((destination) => ({ destination, tabs: visibleEntries(destination.tabs, access) }))
    .filter((d) => d.tabs.length > 0);
}

/** The settings groups this person can open, each with its visible pages. */
export function visibleSettingsGroups(
  access: NavAccess,
): { group: SettingsGroup; pages: NavEntry[] }[] {
  return SETTINGS_GROUPS
    .map((group) => ({ group, pages: visibleEntries(group.pages, access) }))
    .filter((g) => g.pages.length > 0);
}

export type NavLocation =
  | { kind: "destination"; destination: Destination; entry: NavEntry }
  | { kind: "settings"; group: SettingsGroup; entry: NavEntry }
  | { kind: "unlisted"; entry: NavEntry };

/** Where a route sits in the model, or null for one the model does not hold
 *  (a redirect stub, a page outside the shell). */
export function locate(pathname: string): NavLocation | null {
  for (const destination of DESTINATIONS) {
    const entry = destination.tabs.find((tab) => matchesEntry(pathname, tab));
    if (entry) return { kind: "destination", destination, entry };
  }
  for (const group of SETTINGS_GROUPS) {
    const entry = group.pages.find((page) => matchesEntry(pathname, page));
    if (entry) return { kind: "settings", group, entry };
  }
  const entry = UNLISTED_PAGES.find((page) => matchesEntry(pathname, page));
  return entry ? { kind: "unlisted", entry } : null;
}

/** Is the route inside the settings context (the one with its own sidebar)? */
export function inSettings(pathname: string): boolean {
  return locate(pathname)?.kind === "settings";
}

/** The tab row of the destination this route belongs to, for this person.
 *  Empty inside Settings, whose sidebar already lists its pages, and for a
 *  route the model does not hold. */
export function tabsFor(pathname: string, access: NavAccess): NavEntry[] {
  const at = locate(pathname);
  return at?.kind === "destination" ? visibleEntries(at.destination.tabs, access) : [];
}

/** Breadcrumb label keys, outermost first: destination and tab, or Settings,
 *  group and page. A page that carries its destination's own name is said
 *  once. */
export function breadcrumbFor(pathname: string): string[] {
  const at = locate(pathname);
  if (!at) return [];
  if (at.kind === "unlisted") return [at.entry.labelKey];
  if (at.kind === "settings") return [SETTINGS_LABEL_KEY, at.group.labelKey, at.entry.labelKey];
  const entry = (at.entry.shownAs && at.destination.tabs.find((tab) => tab.href === at.entry.shownAs)) || at.entry;
  return entry.labelKey === at.destination.labelKey
    ? [entry.labelKey]
    : [at.destination.labelKey, entry.labelKey];
}

export type RowTab = Pick<NavEntry, "href" | "exact" | "alsoUnder" | "more" | "shownAs">;

/** A tab row as drawn: the tabs in the row, the ones under "More", and the
 *  one lit for this route. One tab is lit at most, the first that matches,
 *  or the tab a matching entry is `shownAs` when that tab is in the row; an
 *  entry shown as a tab of the row is left out of both lists. */
export function arrangeRow<T extends RowTab>(
  pathname: string,
  tabs: readonly T[],
): { primary: T[]; more: T[]; active?: string } {
  const inRow = new Set(tabs.filter((tab) => !tab.more).map((tab) => tab.href));
  const standsIn = (tab: T) => Boolean(tab.shownAs && inRow.has(tab.shownAs));
  const hit = tabs.find((tab) => matchesEntry(pathname, tab));
  const active = hit && standsIn(hit) ? hit.shownAs : hit?.href;
  const kept = tabs.filter((tab) => !standsIn(tab));
  return { primary: kept.filter((tab) => !tab.more), more: kept.filter((tab) => tab.more), active };
}

/** Every entry of the model, in order: the list a test or a search index
 *  walks. */
export function allEntries(): NavEntry[] {
  return [
    ...DESTINATIONS.flatMap((d) => [...d.tabs]),
    ...SETTINGS_GROUPS.flatMap((g) => [...g.pages]),
  ];
}
