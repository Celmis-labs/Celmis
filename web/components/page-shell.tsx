"use client";

/**
 * Page layout primitives.
 *
 * Pages had drifted into six different container widths (3xl–6xl) and three
 * spacing rhythms, so moving between them felt like moving between apps. There
 * are really only two kinds of page here, so there are two widths:
 *
 *   "standard" — forms, settings, admin panels. Comfortable reading measure.
 *   "wide"     — lists, tables, diffs, and every page with SectionTabs.
 *
 * Everything else (padding, vertical rhythm) is fixed on purpose.
 */

import Link from "next/link";
import { ArrowLeftIcon, EllipsisIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const WIDTHS = {
  // A reading measure. Prose and forms get worse past roughly 90 characters
  // a line, so this one does NOT grow with the monitor.
  standard: "max-w-5xl",
  // Lists, tables, diffs and every page with SectionTabs. This was max-w-6xl
  // (1152px), which on a 2200px screen left the content using under half the
  // width with the page title floating in the middle of a 400px gutter.
  //
  // Raising it is not only about filling space: the header rows here are
  // responsive, so with the extra width the page controls move up beside the
  // title instead of taking their own row, help text stops wrapping to two
  // lines, and a screenful shows the content instead of the chrome.
  //
  // Below 1152px nothing changes — this only raises a ceiling.
  wide: "max-w-[1680px]",
} as const;

export function PageShell({
  children,
  width = "standard",
  className,
}: {
  children: React.ReactNode;
  width?: keyof typeof WIDTHS;
  className?: string;
}) {
  return (
    <div className={cn("mx-auto w-full p-4 sm:p-8 space-y-6", WIDTHS[width], className)}>
      {children}
    </div>
  );
}

/**
 * Title + description + optional right-aligned actions + optional tab row.
 *
 * The breadcrumb bar already says *where* you are, so this says *what this
 * page does* — one sentence, present tense, no marketing. `tabs` takes a
 * <SectionTabs> row that renders full-width under the title block.
 *
 * Two looks, chosen by `variant`:
 *
 *   "legacy"   (default) the header every page has today: icon and badge
 *              allowed, `actions` on the right. Nothing about it changes.
 *   "current"  the new rules: an optional back link and mono identifier above
 *              the title, no icon and no badge, an optional status pill after
 *              the title, a one-line description that hides below 768px,
 *              up to two `secondary` actions + one `primary` + an `overflow`
 *              menu, then the tabs. At most 88px tall before the tabs. A page
 *              that builds an object (a repository, a run) passes `loading`
 *              until the title is known.
 *
 * The switch is a prop on the one component, not a second export, so that a
 * page changes look by adding `variant="current"` and the legacy branch can be
 * deleted in one place once the last page has moved. The new props are ignored
 * by the legacy look, and `icon` / `badge` by the new one, so a half-migrated
 * page cannot show both.
 */
export function PageHeader(props: PageHeaderProps) {
  if (props.variant === "current") return <CurrentPageHeader {...props} />;
  return <LegacyPageHeader {...props} />;
}

export interface PageHeaderMenuItem {
  key: string;
  label: string;
  onSelect?: () => void;
  /** A link instead of a command. */
  href?: string;
  /** Drawn in the danger colour, after a separator. */
  danger?: boolean;
  disabled?: boolean;
}

export interface PageHeaderProps {
  /** `data-tour` id of the page (src/automation/ui_catalogue.py). */
  tour?: string;
  title: React.ReactNode;
  description?: React.ReactNode;
  /** Small inline marker next to the title, e.g. <WorkspaceBadge/>. */
  badge?: React.ReactNode;
  icon?: React.ReactNode;
  actions?: React.ReactNode;
  /** A <SectionTabs> row rendered under the title block. */
  tabs?: React.ReactNode;
  /** Which look. Default "legacy". */
  variant?: "legacy" | "current";
  /** `current`: link back to the list this page belongs to. */
  backHref?: string;
  /** `current`: its text, e.g. "Repositories". */
  backLabel?: string;
  /** `current`: an id or slug in the mono face, e.g. "PROJ-123". */
  identifier?: string;
  /** `current`: a <StatusPill> after the title. */
  status?: React.ReactNode;
  /** `current`: up to two quieter Buttons (outline), left of the primary. A third is dropped. */
  secondary?: React.ReactNode[];
  /** `current`: the one Button this page exists for. */
  primary?: React.ReactNode;
  /** `current`: everything else, in a "More actions" menu. */
  overflow?: PageHeaderMenuItem[];
  /** `current`: show a title skeleton (object pages, while the object loads). */
  loading?: boolean;
  /**
   * `current`: from which width the actions sit beside the title rather than
   * under it. `md` by default; `lg` for a page whose action is a wide control
   * (a picker), so the one-line description is not cut short at 768-1023px.
   */
  actionsBeside?: "md" | "lg";
}

function LegacyPageHeader({
  title,
  description,
  icon,
  badge,
  actions,
  tabs,
  tour,
}: PageHeaderProps) {
  return (
    <div data-tour={tour}>
      {/* One column on a phone. 390px cannot hold a title that already needs
          three lines, a workspace name and a "New …" button on one row: the
          title floors at its longest word and the other two overflow the
          column and land on top of it. The desktop single row returns at sm. */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
        <div className="min-w-0">
          {/* Wrapping is what keeps the badge off the title: flex breaks lines
              on each item's *unshrunk* width, so a title too long for one line
              carries the badge down with it, while a short title keeps the
              badge inline the way it has always been. */}
          <h1 className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-2xl font-semibold tracking-tight">
            {/* Icon and title are one unit, or wrapping strands the icon alone
                on the line above the title it belongs to. min-w-0 twice
                because a flex item refuses to shrink past its longest word by
                default — the title has to be allowed to wrap, or it pushes
                everything after it out of the page. */}
            <span className="flex min-w-0 items-center gap-2">
              {icon}
              <span className="min-w-0 break-words">{title}</span>
            </span>
            {/* A workspace name is user data of arbitrary length, so it is
                clamped to the line and cut off. Anything else lets one long
                name decide the width of every header in the app. */}
            {badge && (
              <span className="flex min-w-0 max-w-full items-center [&>*]:min-w-0 [&>*]:max-w-full [&>*]:truncate">
                {badge}
              </span>
            )}
          </h1>
          {description && (
            <p className="mt-1 text-sm text-[var(--color-muted-foreground)]">
              {description}
            </p>
          )}
        </div>
        {/* Right-aligned on its own row below the title on phones, where the
            row is full width; at sm the box is content-sized again, so
            justify-end and the wrap are inert and the desktop row is intact.
            Sizing is left to the callers — some pass an icon-only button that
            would look absurd stretched across the screen. */}
        {/* At most 60% of the row from sm up: a page with many actions wraps
            them, right-aligned, instead of squeezing the title to a word a
            line. */}
        {actions && (
          <div className="flex shrink-0 flex-wrap items-center justify-end gap-2 sm:max-w-[60%]">{actions}</div>
        )}
      </div>
      {tabs && <div className="mt-4">{tabs}</div>}
    </div>
  );
}

/** Secondary actions a header shows; the rest of the rule ("beyond three go to
 *  overflow") is the caller's, which owns the menu items. */
export const MAX_SECONDARY_ACTIONS = 2;

function CurrentPageHeader({
  title,
  description,
  actions,
  tabs,
  tour,
  backHref,
  backLabel,
  identifier,
  status,
  secondary,
  primary,
  overflow,
  loading = false,
  actionsBeside = "md",
}: PageHeaderProps) {
  const t = useT();
  const shownSecondary = (secondary ?? []).slice(0, MAX_SECONDARY_ACTIONS);
  const hasActions = shownSecondary.length > 0 || !!primary || !!actions || (overflow?.length ?? 0) > 0;
  const hasTopLine = !!backHref || !!identifier;

  return (
    <div data-tour={tour} data-header="current">
      <div className={cn(
        "flex flex-col gap-3",
        actionsBeside === "lg"
          ? "lg:flex-row lg:items-start lg:justify-between lg:gap-4"
          : "md:flex-row md:items-start md:justify-between md:gap-4",
      )}>
        <div className="min-w-0 max-w-full">
          {hasTopLine && (
            <div className="flex min-w-0 items-center gap-2 text-xs leading-5 text-[var(--color-muted-foreground)]">
              {backHref && (
                <Link
                  href={backHref}
                  // 24px tall at least (WCAG 2.5.8): the line is 20px, so
                  // the link would otherwise be the smallest target on the
                  // page. On a phone an invisible extension takes the
                  // target to 44px without moving the title.
                  className="relative -ml-1 inline-flex min-h-6 min-w-0 items-center gap-1 rounded-md px-1 hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] max-md:after:absolute max-md:after:inset-x-0 max-md:after:-inset-y-2.5 max-md:after:content-['']"
                >
                  <ArrowLeftIcon aria-hidden className="size-3.5 shrink-0" />
                  <span className="truncate">{backLabel ?? t("ui.frame.header.back")}</span>
                </Link>
              )}
              {backHref && identifier && <span aria-hidden>/</span>}
              {identifier && <span className="min-w-0 truncate font-mono">{identifier}</span>}
            </div>
          )}
          <div className="flex min-w-0 items-center gap-2">
            {loading ? (
              <h1 aria-busy="true" className="flex h-7 items-center">
                <span className="sr-only">{t("ui.frame.header.loading")}</span>
                <Skeleton className="h-6 w-56 max-w-full" />
              </h1>
            ) : (
              <h1
                title={typeof title === "string" ? title : undefined}
                className="min-w-0 break-words text-xl font-semibold leading-7 tracking-tight md:truncate"
              >
                {title}
              </h1>
            )}
            {!loading && status && <span className="shrink-0">{status}</span>}
          </div>
          {description && !loading && (
            // Hidden on a phone. Between 768 and 1279px the header buttons
            // leave the description little room, so it may take two lines
            // there; from 1280px it is one line, cut with an ellipsis, and
            // the full text is in the tooltip. On a phone it is kept for a
            // screen reader (sr-only, not display:none).
            <p
              title={typeof description === "string" ? description : undefined}
              className="max-md:sr-only text-sm leading-5 text-[var(--color-muted-foreground)] md:line-clamp-2 xl:block xl:truncate"
            >
              {description}
            </p>
          )}
        </div>
        {hasActions && (
          <div className={cn(
            "flex shrink-0 flex-wrap items-center gap-2",
            actionsBeside === "lg" ? "lg:justify-end" : "md:justify-end",
          )}>
            {shownSecondary.map((node, i) => (
              <span key={i} className="inline-flex">{node}</span>
            ))}
            {actions}
            {primary}
            {overflow && overflow.length > 0 && <OverflowMenu items={overflow} />}
          </div>
        )}
      </div>
      {tabs && <div className="mt-4">{tabs}</div>}
    </div>
  );
}

function OverflowMenu({ items }: { items: PageHeaderMenuItem[] }) {
  const t = useT();
  const normal = items.filter((i) => !i.danger);
  const danger = items.filter((i) => i.danger);
  const render = (item: PageHeaderMenuItem) => {
    const cls = item.danger ? "text-[var(--color-destructive)] focus:text-[var(--color-destructive)]" : undefined;
    if (item.href) {
      return (
        <DropdownMenuItem key={item.key} asChild disabled={item.disabled} className={cls}>
          <Link href={item.href}>{item.label}</Link>
        </DropdownMenuItem>
      );
    }
    return (
      <DropdownMenuItem key={item.key} disabled={item.disabled} onSelect={() => item.onSelect?.()} className={cls}>
        {item.label}
      </DropdownMenuItem>
    );
  };
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="icon" aria-label={t("ui.frame.header.moreActions")}>
          <EllipsisIcon aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {normal.map(render)}
        {normal.length > 0 && danger.length > 0 && <DropdownMenuSeparator />}
        {danger.map(render)}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
