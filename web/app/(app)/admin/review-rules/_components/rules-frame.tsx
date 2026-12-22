"use client";

// Page-local: the frame the four Rules pages share (header, kind strip,
// scope picker, state filter). No shared component covers a destination that
// is one page to the user and four routes in the app.

import * as React from "react";
import Link from "next/link";

import { PageHeader, type PageHeaderMenuItem } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button } from "@/components/ui/button";
import { SearchField } from "@/components/ui/search-field";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { StatusPill, type RunStatus } from "@/components/ui/status";
import { useT } from "@/lib/i18n";
import { keepCurrentInView } from "@/lib/keep-in-view";
import { useMediaQuery } from "@/lib/use-media-query";
import { useNavAccess } from "@/lib/use-nav-access";
import { cn } from "@/lib/utils";
import { STATE_FILTERS, stripKeyTarget, type StateFilter } from "./rules-logic";

export type RulesKind = "rules" | "memories" | "checks" | "deprecations";

const KIND_HREF: Record<RulesKind, string> = {
  rules: "/admin/review-rules",
  memories: "/memories",
  checks: "/admin/compliance",
  deprecations: "/admin/deprecations",
};
/** Only rules and memories are narrowed to a repository. */
const KIND_HAS_SCOPE: Record<RulesKind, boolean> = {
  rules: true, memories: true, checks: false, deprecations: false,
};

/** The header every Rules page wears: the name of the kind that is open (the
 *  same word as the current entry of the kind strip and of the section tab),
 *  one short line, the destination's tabs, and the page's own actions. */
export function RulesHeader({
  current, tour, primary, overflow = [],
}: {
  current: RulesKind;
  tour?: string;
  primary?: React.ReactNode;
  /** Page-specific items; "Review settings" is always last. */
  overflow?: PageHeaderMenuItem[];
}) {
  const t = useT();
  return (
    <PageHeader
      variant="current"
      tour={tour}
      title={t(`admin.reviewRules.kind.${current}`)}
      description={t("admin.reviewRules.pageDesc")}
      tabs={<SectionTabs set="review" />}
      primary={primary}
      overflow={[
        ...overflow,
        { key: "review-settings", label: t("admin.reviewRules.openReviewSettings"), href: "/review-settings" },
      ]}
    />
  );
}

/** Blocking checks and deprecations are written with `require_admin`
 *  (src/api/deps.py): a global administrator only, whatever the role in the
 *  workspace. Anybody else gets a 403 on every write, so the controls are not
 *  drawn for them. The API stays the real gate; this only decides what to draw. */
export function useAdminScope(): boolean {
  return useNavAccess().isAdmin;
}

/** Wide enough for every column of a Rules table without a sideways scroll. */
export function useWideTable(): boolean {
  return useMediaQuery("(min-width: 1280px)", true);
}

/** A side panel's title that wraps instead of being cut: a rule's title can be
 *  200 characters, and on a phone the panel was the only place to read it. */
export function PanelTitle({ text, mono = false }: { text: string; mono?: boolean }) {
  return (
    <span
      title={text}
      data-panel-title
      className={cn("block whitespace-normal break-words [overflow-wrap:anywhere]", mono && "font-mono text-sm")}
    >
      {text}
    </span>
  );
}

/** Rules | Memories | Blocking checks | Deprecations: four routes, one strip.
 *  Plain links, so each page keeps its own URL; the current one is marked. */
export function RulesKindNav({
  current, repo, showMemories, pending, scope,
}: {
  current: RulesKind;
  repo: string | null;
  /** Memories are for owners, admins and editors: the entry is left out for others. */
  showMemories: boolean;
  /** Proposals waiting for a person, for the page that is open. */
  pending?: { count: number; onShow?: () => void };
  /** The repository picker (rules and memories). It sits on this row, with
   *  the list it narrows, not beside the title: at 768px the picker and the
   *  page's buttons left the title three letters wide. */
  scope?: React.ReactNode;
}) {
  const t = useT();
  const navRef = React.useRef<HTMLElement>(null);
  const kinds: RulesKind[] = ["rules", ...(showMemories || current === "memories" ? ["memories" as const] : []), "checks", "deprecations"];
  const hrefFor = (k: RulesKind) =>
    repo && KIND_HAS_SCOPE[k] ? `${KIND_HREF[k]}?repo=${encodeURIComponent(repo)}` : KIND_HREF[k];

  // On a phone the strip scrolls: the open kind is scrolled into view, or
  // "Deprecations" sits past the right edge and reads "Dep".
  React.useLayoutEffect(() => {
    keepCurrentInView(navRef.current);
  }, [current, kinds.length]);

  // Links, so Tab goes through them; the arrows move along the strip as they
  // do in every other row of tabs.
  const onKeyDown = (e: React.KeyboardEvent<HTMLUListElement>) => {
    const links = Array.from(e.currentTarget.querySelectorAll<HTMLAnchorElement>("a"));
    const at = links.indexOf(document.activeElement as HTMLAnchorElement);
    if (at < 0) return;
    const to = stripKeyTarget(e.key, at, links.length);
    if (to === null) return;
    e.preventDefault();
    links[to]?.focus();
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <div className="flex min-w-0 max-w-full flex-wrap items-center gap-x-3 gap-y-2">
          <nav
            ref={navRef}
            aria-label={t("admin.reviewRules.kind.label")}
            className="-mx-1 max-w-full overflow-x-auto px-1 py-1"
          >
            <ul onKeyDown={onKeyDown} className="m-0 inline-flex list-none gap-0.5 rounded-lg bg-[var(--color-muted)] p-0.5">
              {kinds.map((k) => {
                const active = k === current;
                return (
                  <li key={k}>
                    <Link
                      href={hrefFor(k)}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "inline-flex h-10 items-center whitespace-nowrap rounded-md px-3 text-sm transition-colors sm:h-8",
                        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]",
                        active
                          ? "bg-[var(--color-card)] font-medium text-[var(--color-foreground)] shadow-[var(--shadow-xs)]"
                          : "text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)]",
                      )}
                    >
                      {t(`admin.reviewRules.kind.${k}`)}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </nav>
          {pending && pending.count > 0 && (
            <Button
              variant="ghost"
              size="sm"
              onClick={pending.onShow}
              disabled={!pending.onShow}
              className="text-[var(--color-foreground)]"
            >
              {t("admin.reviewRules.pendingReview")}
              <StatusPill status="waiting" label={String(pending.count)} icon />
            </Button>
          )}
        </div>
        {scope}
      </div>
      <p className="text-sm text-[var(--color-muted-foreground)]">{t(`admin.reviewRules.hint.${current}`)}</p>
    </div>
  );
}

/** Which repository the list is for: the whole workspace, or one repository.
 *  One control on the kind strip's row instead of a card of its own. */
export function ScopeSelect({
  repo, repoSlugs, onChange,
}: {
  repo: string | null;
  repoSlugs: string[];
  onChange: (repo: string | null) => void;
}) {
  const t = useT();
  const options = React.useMemo(() => {
    const list = [{ value: "", label: t("admin.reviewRules.scopeWorkspaceShort") }];
    for (const slug of repoSlugs) list.push({ value: slug, label: slug });
    // A repository named in the URL that this person cannot list stays visible.
    if (repo && !repoSlugs.includes(repo)) list.push({ value: repo, label: repo });
    return list;
  }, [repoSlugs, repo, t]);
  return (
    <div className="flex items-center gap-2">
      <label htmlFor="rules-scope" className="text-sm text-[var(--color-muted-foreground)]">
        {t("admin.reviewRules.scopeShort")}
      </label>
      <Select
        id="rules-scope"
        value={repo ?? ""}
        onChange={(v) => onChange(v === "" ? null : v)}
        options={options}
        className="w-44 max-w-[55vw]"
      />
    </div>
  );
}

/** State of one rule, memory or check as a pill: icon and word, never colour alone. */
export function StatePill({ state, label }: { state: "active" | "pending" | "rejected" | "disabled"; label: string }) {
  const status: RunStatus = state === "active" ? "success" : state === "pending" ? "waiting" : "skipped";
  return <StatusPill status={status} label={label} icon />;
}

/** The row above the table: state filter at the left, search at the right. */
export function StateToolbar({
  states, value, onValueChange, counts, label, stateLabel, search, onSearch, searchLabel,
}: {
  /** The states this kind has; they are drawn in the one order of STATE_FILTERS. */
  states: readonly StateFilter[];
  value?: StateFilter;
  onValueChange?: (v: StateFilter) => void;
  counts?: Partial<Record<StateFilter, number>>;
  label?: string;
  stateLabel?: (s: StateFilter) => string;
  search: string;
  onSearch: (v: string) => void;
  searchLabel: string;
}) {
  return (
    <>
      {states.length > 0 && (
      <div className="min-w-0 max-w-full">
        <SegmentedControl
          semantics="tabs"
          tone="neutral"
          size="sm"
          label={label ?? ""}
          value={value ?? "active"}
          onValueChange={(v) => onValueChange?.(v)}
          segments={STATE_FILTERS.filter((s) => states.includes(s)).map((s) => ({
            value: s,
            label: stateLabel?.(s) ?? s,
            count: counts?.[s],
          }))}
        />
      </div>
      )}
      <div className="w-full sm:ml-auto sm:w-64">
        <SearchField value={search} onChange={onSearch} label={searchLabel} />
      </div>
    </>
  );
}
