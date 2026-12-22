"use client";

/**
 * The new shell: seven destinations and one settings context.
 *
 * A second shell beside `app-shell.tsx`, not a replacement for it. A person
 * turns it on and off in the account menu (see lib/ui-v2.ts), and both draw
 * the same pages at the same URLs: this one only changes where the links are
 * and how they are grouped. What it shows comes from `lib/navigation.ts`.
 *
 * The parts a person does not expect to differ are shared with the classic
 * shell, not written again: the workspace switcher, the account menu with its
 * language and theme controls, sign-out, the sidebar's remembered state, the
 * drawer, ⌘B, the tour and the agent launcher.
 */

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { AnimatePresence, useReducedMotion } from "motion/react";
import * as m from "motion/react-m";
import {
  ActivityIcon, AppWindowIcon, ArrowLeftIcon, BellIcon, BellRingIcon, Building2Icon, CableIcon,
  ChevronRightIcon, CircleIcon, CodeXmlIcon, CoinsIcon, CpuIcon, FactoryIcon, FileUserIcon,
  GitPullRequestIcon, HeartPulseIcon, HouseIcon, KeyRoundIcon, LockKeyholeIcon,
  MessagesSquareIcon, PaletteIcon, PanelLeftIcon, PlugIcon, ScrollTextIcon, SearchIcon, SettingsIcon,
  Share2Icon, SlidersHorizontalIcon, UserCogIcon, UserIcon, UserPlusIcon, UsersIcon,
} from "lucide-react";

import {
  RAIL_WIDTH, RailAccount, SIDEBAR_EASE, SIDEBAR_WIDTH, useShortcutLabel,
  WorkspaceSwitcher,
  type ShellChrome,
} from "@/components/app-shell";
import { BrandMark } from "@/components/brand-mark";
import { openCommandPalette } from "@/components/command-palette";
import { FloatingTooltip } from "@/components/ui/tooltip";
import { useT } from "@/lib/i18n";
import {
  breadcrumbFor, type DestinationId, locate, SETTINGS_LABEL_KEY, visibleDestinations,
  visibleSettingsGroups,
} from "@/lib/navigation";
import { useNavAccess } from "@/lib/use-nav-access";
import { cn } from "@/lib/utils";

type Icon = typeof HouseIcon;

const DESTINATION_ICON: Record<DestinationId, Icon> = {
  home: HouseIcon,
  code: CodeXmlIcon,
  ask: MessagesSquareIcon,
  review: GitPullRequestIcon,
  factory: FactoryIcon,
  operations: ActivityIcon,
};

/** The tour's anchors, on the destinations that took over from the sections
 *  it was written for (lib/tour.ts). */
const DESTINATION_TOUR: Partial<Record<DestinationId, string>> = {
  code: "nav-repos",
  ask: "nav-qa",
  review: "nav-reviews",
  factory: "nav-agent",
};

/** The rail has no room for a label, so every settings page has an icon of
 *  its own. A page added to the model without one gets the plain dot. */
const SETTINGS_ICON: Record<string, Icon> = {
  "/settings": UserIcon,
  "/settings/appearance": PaletteIcon,
  "/settings/notifications": BellRingIcon,
  "/settings/mcp": PlugIcon,
  "/admin/workspaces": Building2Icon,
  "/admin/teams": UsersIcon,
  "/admin/access": LockKeyholeIcon,
  "/admin/sharing": Share2Icon,
  "/connections": CableIcon,
  "/settings/llm": CpuIcon,
  "/settings/models": CoinsIcon,
  "/review-settings": SlidersHorizontalIcon,
  "/admin/notifications": BellIcon,
  "/admin/health": HeartPulseIcon,
  "/admin/users": UserCogIcon,
  "/admin/access-requests": UserPlusIcon,
  "/admin/oauth-clients": AppWindowIcon,
  "/admin/mcp-tokens": KeyRoundIcon,
  "/admin/gdpr": FileUserIcon,
  "/admin/logs": ScrollTextIcon,
};

/** Where the person was before they opened Settings, so "Back" returns there
 *  and not to the first page of the product. Per tab, gone with it. */
const LAST_PRODUCT_PATH_KEY = "celmis:last-product-path";

/** One row of the sidebar, at either width: the icon stays where it is, the
 *  label fades and is clipped in the rail, where a tooltip carries it. */
function NavRow({
  href, label, icon: IconComponent, active, expanded, count, tour, onClick,
}: {
  href: string;
  label: string;
  icon: Icon;
  active: boolean;
  expanded: boolean;
  /** The one counter the sidebar may show. Drawn only when it is above zero. */
  count?: number;
  tour?: string;
  onClick?: (e: React.MouseEvent<HTMLAnchorElement>) => void;
}) {
  const t = useT();
  const counted = typeof count === "number" && count > 0;
  return (
    // The wrapper fills the column: inline, it was as wide as the label, so
    // on the rail the link reached far past the 48px and the tooltip sat at
    // the end of the hidden label instead of beside the icon.
    <FloatingTooltip label={label} disabled={expanded} className="flex w-full">
      <Link
        href={href}
        onClick={onClick}
        data-tour={tour}
        aria-current={active ? "page" : undefined}
        className={cn(
          // px-2.5 inside the nav's px-1.5 keeps a 16px icon on the rail's
          // centre line at both widths, as in the classic shell.
          "relative flex min-h-11 w-full shrink-0 items-center gap-2.5 overflow-hidden rounded-md px-2.5 text-dense transition-colors sm:h-8 sm:min-h-0",
          active
            ? "bg-[var(--color-selected)] font-semibold text-[var(--color-selected-foreground)] shadow-[inset_2px_0_0_var(--color-primary)]"
            : "text-[var(--color-muted-foreground)] hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)]",
        )}
      >
        <IconComponent className="h-4 w-4 shrink-0" strokeWidth={1.5} />
        <m.span
          initial={false}
          animate={{ opacity: expanded ? 1 : 0 }}
          transition={{ duration: expanded ? 0.18 : 0.08, delay: expanded ? 0.06 : 0 }}
          className="truncate whitespace-nowrap"
        >
          {label}
        </m.span>
        {counted && expanded && (
          <span
            aria-label={t("nav2.waitingForYou", { count: count })}
            className="ml-auto font-mono text-2xs font-medium text-[var(--color-attention)]"
          >
            {count}
          </span>
        )}
      </Link>
    </FloatingTooltip>
  );
}

export function SidebarV2({
  chrome,
  waitingCount,
}: {
  chrome: ShellChrome;
  /** COUNTER SLOT. The number of runs waiting for the signed-in person, shown
   *  on Factory and nowhere else. Nothing provides it yet, so nothing is
   *  drawn; the Factory inbox passes it here when it exists. */
  waitingCount?: number;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const t = useT();
  const reduceMotion = useReducedMotion();
  const access = useNavAccess();
  const { mobileOpen, setMobileOpen, expanded } = chrome;

  const at = locate(pathname);
  const settingsOpen = at?.kind === "settings";
  const destinations = visibleDestinations(access);
  const settingsGroups = visibleSettingsGroups(access);
  const settingsHref = settingsGroups[0]?.pages[0]?.href;

  // Remember the last page outside Settings, for the way back.
  useEffect(() => {
    if (settingsOpen) return;
    try {
      sessionStorage.setItem(LAST_PRODUCT_PATH_KEY, pathname + window.location.search);
    } catch { /* private mode */ }
  }, [pathname, settingsOpen]);

  const goBack = (e: React.MouseEvent<HTMLAnchorElement>) => {
    let last: string | null = null;
    try { last = sessionStorage.getItem(LAST_PRODUCT_PATH_KEY); } catch { /* private mode */ }
    // Only a path of this app: the value is read back from storage.
    if (!last || !last.startsWith("/") || last.startsWith("//")) return;
    e.preventDefault();
    router.push(last);
  };

  return (
    <>
    <AnimatePresence>
      {mobileOpen && (
        <m.div
          key="backdrop"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.2 }}
          className="fixed inset-0 z-30 bg-black/60 backdrop-blur-[2px] md:hidden"
          onClick={() => setMobileOpen(false)}
          aria-hidden
        />
      )}
    </AnimatePresence>
    {/* The same box as the classic sidebar: a drawer below md, a sticky
        one-viewport column above it whose width follows --sb-w. The reasons
        for each class are written there. */}
    <m.aside
      id="app-sidebar"
      aria-label={settingsOpen ? t("nav2.settingsNavigation") : t("shell.navigation")}
      role={mobileOpen ? "dialog" : undefined}
      aria-modal={mobileOpen || undefined}
      initial={false}
      animate={{ "--sb-w": `${expanded ? SIDEBAR_WIDTH : RAIL_WIDTH}px` } as never}
      style={{ "--sb-w": `${expanded ? SIDEBAR_WIDTH : RAIL_WIDTH}px` } as React.CSSProperties}
      transition={{ duration: reduceMotion ? 0 : 0.26, ease: SIDEBAR_EASE }}
      className={cn(
        "fixed inset-y-0 left-0 z-40 w-60 shrink-0 overflow-hidden border-r border-[var(--color-border)] bg-[var(--color-card)] flex flex-col pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)] transition-transform duration-300 ease-[cubic-bezier(0.32,0.72,0,1)] motion-reduce:transition-none",
        "md:sticky md:top-0 md:bottom-auto md:h-[100dvh] md:w-[var(--sb-w)] md:z-auto md:visible md:translate-x-0 md:pt-0 md:pb-0",
        mobileOpen ? "translate-x-0 shadow-[var(--shadow-lg)]" : "-translate-x-full invisible",
      )}
    >
      {/* Top: the workspace, then the way to search. */}
      <div className={cn("shrink-0 px-1.5 pt-2", expanded ? "flex items-center gap-1.5" : "flex flex-col items-center gap-1.5")}>
        {/* Named by hidden text, not aria-label: the mark shows "Cl", and a
            name has to start with what is written on the link (WCAG 2.5.3). */}
        <Link href="/dashboard" className="shrink-0 px-1">
          <BrandMark size="sm" />
          <span className="sr-only">Celmis</span>
        </Link>
        <div className={cn("min-w-0", expanded && "flex-1")}>
          <WorkspaceSwitcher placement={expanded ? "sidebar" : "rail"} />
        </div>
      </div>

      {/* The trigger of the command palette (⌘K / Ctrl+K), which is mounted
          once in the authenticated layout. Every page the person may open,
          the search page among them, is reached from it. */}
      <div data-slot="command-palette-trigger" className="shrink-0 px-1.5 pt-2">
        <FloatingTooltip label={t("nav.search")} disabled={expanded} className="flex w-full">
          <button
            type="button"
            onClick={() => {
              // From the phone drawer: the palette replaces it rather than
              // opening on top of a second modal.
              if (mobileOpen) setMobileOpen(false);
              openCommandPalette();
            }}
            aria-keyshortcuts="Meta+K Control+K"
            aria-haspopup="dialog"
            className={cn(
              "flex min-h-11 w-full items-center gap-2.5 overflow-hidden rounded-md px-2.5 text-dense text-[var(--color-muted-foreground)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)] sm:h-8 sm:min-h-0",
              expanded && "border border-[var(--color-border)]",
            )}
          >
            <SearchIcon className="h-4 w-4 shrink-0" strokeWidth={1.5} />
            <span className={cn("truncate whitespace-nowrap", !expanded && "sr-only")}>{t("nav.search")}</span>
          </button>
        </FloatingTooltip>
      </div>

      <nav
        className={cn(
          "min-h-0 flex-1 overflow-y-auto overscroll-contain px-1.5 py-2",
          !expanded && "[scrollbar-width:none] [&::-webkit-scrollbar]:hidden",
        )}
      >
        {settingsOpen ? (
          // The settings context: its own sidebar, and a way back.
          <div className="flex flex-col gap-0.5" data-nav="settings">
            <NavRow
              href="/dashboard"
              onClick={goBack}
              label={t("nav2.backToProduct")}
              icon={ArrowLeftIcon}
              active={false}
              expanded={expanded}
            />
            {expanded && (
              <div className="px-2.5 pb-1 pt-3 text-sm font-semibold text-[var(--color-foreground)]">
                {t(SETTINGS_LABEL_KEY)}
              </div>
            )}
            {settingsGroups.map(({ group, pages }) => (
              <section key={group.id} aria-label={t(group.labelKey)} className="flex flex-col gap-0.5">
                {expanded ? (
                  <h2 className="px-2.5 pb-1 pt-3 font-mono text-2xs uppercase tracking-wide text-[var(--color-muted-foreground)]">
                    {t(group.labelKey)}
                  </h2>
                ) : (
                  <div className="mx-2 my-2 h-px bg-[var(--color-border)]" aria-hidden />
                )}
                <ul className="flex flex-col gap-0.5">
                  {pages.map((page) => (
                    <li key={page.href}>
                      <NavRow
                        href={page.href}
                        label={t(page.labelKey)}
                        icon={SETTINGS_ICON[page.href] ?? CircleIcon}
                        active={at?.kind === "settings" && at.entry.href === page.href}
                        expanded={expanded}
                      />
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        ) : (
          <div data-nav="product">
            <ul className="flex flex-col gap-0.5" data-tour="nav">
              {destinations.map(({ destination, tabs }) => (
                <li key={destination.id}>
                  <NavRow
                    // The first tab the person can open: a destination never
                    // leads to a refusal.
                    href={(tabs.find((tab) => !tab.more) ?? tabs[0]).href}
                    label={t(destination.labelKey)}
                    icon={DESTINATION_ICON[destination.id]}
                    active={at?.kind === "destination" && at.destination.id === destination.id}
                    expanded={expanded}
                    count={destination.id === "factory" ? waitingCount : undefined}
                    tour={DESTINATION_TOUR[destination.id]}
                  />
                </li>
              ))}
            </ul>
            {settingsHref && (
              <>
                <div className="mx-1 my-2 h-px bg-[var(--color-border)]" aria-hidden />
                <NavRow
                  href={settingsHref}
                  label={t(SETTINGS_LABEL_KEY)}
                  icon={SettingsIcon}
                  active={false}
                  expanded={expanded}
                />
              </>
            )}
          </div>
        )}
      </nav>

      {/* Footer: one row for the account. Language, theme, the switch back
          to the classic navigation and sign-out are in its menu. */}
      <div className={cn("shrink-0 border-t border-[var(--color-border)] p-1.5", !expanded && "flex justify-center py-2")}>
        <RailAccount expanded={expanded} />
      </div>
    </m.aside>
    </>
  );
}

export function TopBarV2({ chrome }: { chrome: ShellChrome }) {
  const pathname = usePathname();
  const t = useT();
  const shortcut = useShortcutLabel();
  const crumbs = breadcrumbFor(pathname);
  const { sidebarOpen, mobileOpen, setMobileOpen, toggleSidebar } = chrome;
  const toggleLabel = sidebarOpen ? t("shell.collapseSidebar") : t("shell.expandSidebar");

  return (
    <>
    <div className="sticky top-0 z-10 flex h-[calc(2.75rem_+_env(safe-area-inset-top))] shrink-0 items-center gap-2 overflow-x-clip border-b border-[var(--color-border)] bg-[var(--color-background)]/85 px-4 pt-[env(safe-area-inset-top)] backdrop-blur sm:gap-3">
      <button
        type="button"
        onClick={() => setMobileOpen(true)}
        // It opens the navigation as a panel over the page; nothing expands.
        aria-label={t("shell.navigation")}
        aria-controls="app-sidebar"
        aria-expanded={mobileOpen}
        className="-ml-1.5 grid size-11 shrink-0 place-items-center rounded-md text-[var(--color-muted-foreground)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)] md:hidden"
      >
        <PanelLeftIcon className="h-5 w-5" />
      </button>
      <span className="hidden md:inline-flex">
        <FloatingTooltip label={toggleLabel} shortcut={shortcut} side="bottom">
          <button
            type="button"
            onClick={toggleSidebar}
            aria-label={toggleLabel}
            aria-controls="app-sidebar"
            aria-expanded={sidebarOpen}
            aria-keyshortcuts="Meta+B Control+B"
            className="shrink-0 rounded-md p-1.5 text-[var(--color-muted-foreground)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)]"
          >
            <PanelLeftIcon className="h-4 w-4" />
          </button>
        </FloatingTooltip>
      </span>
      {crumbs.length > 0 && (
        <nav className="flex min-w-0 items-center gap-1.5 text-xs" aria-label={t("nav2.breadcrumb")}>
          {crumbs.map((key, i) => {
            const last = i === crumbs.length - 1;
            return last ? (
              <span key={key} aria-current="page" className="truncate font-medium text-[var(--color-foreground)]">
                {t(key)}
              </span>
            ) : (
              // The outer levels are the least useful part on a narrow
              // bar: dropped before the page's own name is squeezed.
              <span key={key} className="hidden shrink-0 items-center gap-1.5 sm:flex">
                <span className="text-[var(--color-muted-foreground)]">{t(key)}</span>
                <ChevronRightIcon className="h-3 w-3 text-[var(--color-muted-foreground)]" />
              </span>
            );
          })}
        </nav>
      )}
    </div>
    </>
  );
}
