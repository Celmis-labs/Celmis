/**
 * The pages the harness photographs, and the ones it does not.
 *
 * This list is written out, not discovered from `app/`: a page that appears
 * or disappears should be a visible edit here, with its name and its reason,
 * and not a screenshot that silently joins or leaves the baseline.
 */

export type Mask = {
  /** CSS selector of the region painted over before the picture is taken. */
  selector: string;
  /** Why the region cannot be compared. Shown in the README. */
  reason: string;
};

export type Route = {
  /** Stable name used in file names. Never contains an id. */
  slug: string;
  /** Path to open. A detail route has `detail` instead and no fixed path. */
  path?: string;
  /** A page that needs an existing object: where its list is, and what a
   *  link to one looks like. The first link found is the object used. */
  detail?: { listPath: string; href: RegExp };
  /** Signed out (`public`) or signed in. */
  auth: "public" | "session";
  /** Also photographed at the mobile viewport. */
  mobile?: boolean;
  masks?: Mask[];
  /** Regions taken out of the page (`display: none`) before the picture. For
   *  what a mask cannot cover: a list whose LENGTH changes between runs moves
   *  everything below it. Same shape as a mask, same duty to give a reason. */
  hidden?: Mask[];
};

/** Applied on every page. */
export const GLOBAL_MASKS: Mask[] = [];

/** One entry per authenticated page of the route map, in sidebar order. */
export const ROUTES: Route[] = [
  // Public, outside the shell.
  { slug: "login", path: "/login", auth: "public" },
  { slug: "forgot-password", path: "/forgot-password", auth: "public" },

  // Dashboard.
  { slug: "dashboard", path: "/dashboard", auth: "session", mobile: true },
  { slug: "onboarding", path: "/onboarding", auth: "session" },
  { slug: "capabilities", path: "/capabilities", auth: "session" },

  // Sources.
  { slug: "repositories", path: "/repositories", auth: "session", mobile: true },
  { slug: "dependencies", path: "/dependencies", auth: "session" },
  { slug: "docs", path: "/docs", auth: "session" },
  { slug: "admin-intel", path: "/admin/intel", auth: "session" },

  // Code review.
  { slug: "reviews", path: "/reviews", auth: "session", mobile: true },
  { slug: "pull-requests", path: "/pull-requests", auth: "session", mobile: true },
  { slug: "issues", path: "/issues", auth: "session", mobile: true },
  { slug: "admin-review-rules", path: "/admin/review-rules", auth: "session" },
  { slug: "memories", path: "/memories", auth: "session" },
  { slug: "review-settings", path: "/review-settings", auth: "session" },
  { slug: "analytics", path: "/analytics", auth: "session" },
  { slug: "productivity", path: "/productivity", auth: "session" },
  { slug: "admin-compliance", path: "/admin/compliance", auth: "session" },
  { slug: "admin-deprecations", path: "/admin/deprecations", auth: "session" },

  // Ask the code.
  { slug: "projects", path: "/projects", auth: "session", mobile: true },
  {
    slug: "projects-id",
    detail: { listPath: "/projects", href: /^\/projects\/[^/]+$/ },
    auth: "session",
  },
  {
    slug: "projects-id-chats-id",
    detail: { listPath: "/chats", href: /^\/projects\/[^/]+\/chats\/[^/]+$/ },
    auth: "session",
  },
  { slug: "chats", path: "/chats", auth: "session" },
  { slug: "search", path: "/search", auth: "session" },

  // Agent.
  { slug: "claude", path: "/claude", auth: "session", mobile: true },
  {
    slug: "claude-id",
    detail: { listPath: "/claude", href: /^\/claude\/[^/]+$/ },
    auth: "session",
  },

  // Monitoring.
  { slug: "alerts", path: "/alerts", auth: "session", mobile: true },
  { slug: "admin-notifications", path: "/admin/notifications", auth: "session" },
  { slug: "admin-jobs", path: "/admin/jobs", auth: "session" },
  {
    slug: "admin-audit",
    path: "/admin/audit",
    auth: "session",
    masks: [
      {
        selector: "main div.grid.grid-cols-2",
        reason: "the four totals above the log (calls, tokens in and out, errors) count the same records",
      },
      {
        selector: "main p.leading-relaxed",
        reason: "the count of records and the page number above the log table, which grow with the log",
      },
    ],
    hidden: [
      {
        selector: "main table tbody",
        reason:
          "a live log, newest first: every sign-in and every model call on the instance adds a row " +
          "and pushes the others down, and the page grows with the number of rows, so a mask over " +
          "them moved everything below it",
      },
    ],
  },
  {
    slug: "admin-logs",
    path: "/admin/logs",
    auth: "session",
    hidden: [
      {
        selector: "main div.flex.flex-wrap.items-center.justify-between > div > p",
        reason:
          "the count of buffered log lines, which grows with the log; hidden and not masked because " +
          "a mask is as wide as the text, and the text changes width",
      },
      {
        selector: "main div.space-y-2 > div.flex.flex-wrap",
        reason: "the job counts by status: the set of statuses and every number in it follow the jobs the instance runs",
      },
      {
        selector: "main div.font-mono.overflow-auto",
        reason:
          "the live tail of the API log: it refreshes every 5 seconds and every request on the instance adds " +
          "lines; a mask cannot cover a scroll box whose content changes",
      },
      {
        selector: "main pre",
        reason: "the state snapshot: free disk space and job counts move on their own",
      },
    ],
  },

  // Usage, team and access.
  { slug: "admin-usage", path: "/admin/usage", auth: "session", mobile: true },
  { slug: "admin-workspaces", path: "/admin/workspaces", auth: "session" },
  { slug: "admin-teams", path: "/admin/teams", auth: "session" },
  { slug: "admin-access", path: "/admin/access", auth: "session" },
  { slug: "admin-sharing", path: "/admin/sharing", auth: "session" },

  // Codebase.
  { slug: "codebase", path: "/codebase", auth: "session" },
  { slug: "codebase-search", path: "/codebase/search", auth: "session" },
  {
    slug: "codebase-packs-id",
    detail: { listPath: "/codebase", href: /^\/codebase\/packs\/[^/]+$/ },
    auth: "session",
  },

  // Settings.
  {
    slug: "settings",
    path: "/settings",
    auth: "session",
    mobile: true,
    masks: [
      {
        selector: 'main div.flex.justify-between:has(> span:text-is("Token expires"))',
        reason:
          "the row shows when the session's API token ends, and the web server renews that token " +
          "about every hour, so the date moves on its own",
      },
    ],
  },
  { slug: "settings-llm", path: "/settings/llm", auth: "session" },
  { slug: "settings-models", path: "/settings/models", auth: "session" },
  { slug: "connections", path: "/connections", auth: "session" },
  {
    slug: "settings-mcp",
    path: "/settings/mcp",
    auth: "session",
    hidden: [
      {
        selector: '[data-testid="connected-apps"]',
        reason:
          "the list of connected apps gets one more row with every sign-in on the instance, " +
          "this harness's own included, so the page grows between a capture and a compare",
      },
    ],
  },

  // Administration.
  {
    slug: "admin-health",
    path: "/admin/health",
    auth: "session",
    masks: [
      {
        selector: "main div.grid.gap-x-6.gap-y-2",
        reason:
          "the resource history: the sampler adds a point every 30 seconds, so the charts and their " +
          "averages and maxima (CPU, RAM, requests) change between any two visits",
      },
    ],
  },
  { slug: "admin-gdpr", path: "/admin/gdpr", auth: "session" },
  { slug: "admin-oauth-clients", path: "/admin/oauth-clients", auth: "session" },
  { slug: "admin-users", path: "/admin/users", auth: "session" },
  { slug: "admin-access-requests", path: "/admin/access-requests", auth: "session" },
  { slug: "admin-mcp-tokens", path: "/admin/mcp-tokens", auth: "session" },

  // Unlisted, reachable by address or from the agent widget.
  { slug: "automation", path: "/automation", auth: "session" },
  { slug: "access-request", path: "/access-request", auth: "session" },
];

/** Routes of the route map that are deliberately not photographed. */
export const NOT_COVERED: { path: string; reason: string }[] = [
  {
    path: "/codebase/join/[token]",
    reason: "needs a join token, and opening one joins the pack: the harness only reads",
  },
  { path: "/invite/[token]", reason: "needs a live invite token, which the harness would have to create" },
  { path: "/reset-password", reason: "needs a reset token from an email" },
  { path: "/oauth/consent", reason: "its whole content is the query of a real OAuth request from an MCP client" },
  { path: "/", reason: "renders nothing: the middleware redirects to /login or /dashboard" },
  { path: "/admin/agents", reason: "redirect stub to /review-settings, which is covered" },
  { path: "/admin/agents/[name]", reason: "redirect stub to /review-settings, which is covered" },
  { path: "/admin/review-policies", reason: "redirect stub to /review-settings, which is covered" },
  { path: "/admin/review-policies/[slug]", reason: "redirect stub to /review-settings, which is covered" },
  { path: "/admin/review-defaults", reason: "redirect stub to /review-settings, which is covered" },
  { path: "/byok", reason: "redirect stub to /settings/llm, which is covered" },
  { path: "/codebase/connect", reason: "redirect stub to /settings/mcp, which is covered" },
];

export type Theme = "dark" | "light";
export const THEMES: Theme[] = ["dark", "light"];

export type Viewport = { name: string; width: number; height: number; mobile: boolean };
export const DESKTOP: Viewport = { name: "1440x900", width: 1440, height: 900, mobile: false };
export const MOBILE: Viewport = { name: "390x844", width: 390, height: 844, mobile: true };

export function screenshotName(route: Route, theme: Theme, viewport: Viewport): string {
  return `${route.slug}.${theme}.${viewport.name}.png`;
}

