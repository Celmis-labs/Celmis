"use client";

// Page-local until the shared DataTable (F2) lands; replace then.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Fragment, useSyncExternalStore } from "react";
import { LockKeyholeIcon, TriangleAlertIcon } from "lucide-react";

import type { RepoOut } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { StatusPill } from "@/components/ui/status";
import { Switch } from "@/components/ui/switch";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { BranchEditor } from "./branch-editor";
import { ProgressLine } from "./progress-line";
import { ProviderMark } from "./provider-mark";
import { RepoMenu, type RowAction } from "./repo-menu";
import { agoLabel, checkedAt, formatWhen, indexView, repoProblem } from "./repo-model";

const DESKTOP = "(min-width: 768px)";

/** Whether the table shows all its columns (768px and up). Under that, the
 *  second line a row can carry lives inside the name cell, because a separate
 *  full-width row would add phantom columns to the collapsed table. */
function useIsDesktop(): boolean {
  return useSyncExternalStore(
    (cb) => {
      const m = window.matchMedia(DESKTOP);
      m.addEventListener("change", cb);
      return () => m.removeEventListener("change", cb);
    },
    () => window.matchMedia(DESKTOP).matches,
    () => true,
  );
}

export function repoHref(slug: string, tab?: string): string {
  const base = `/repositories/${encodeURIComponent(slug)}`;
  return tab ? `${base}?tab=${tab}` : base;
}

/** "On · webhook" / "On · polling" / "Off" — the one line about auto-review. */
export function autoReviewText(
  repo: RepoOut, t: (k: string, v?: Record<string, string | number>) => string,
): string {
  if (!repo.auto_review_enabled) return t("repositories.autoOff");
  const mode = repo.auto_review_mode === "webhook" || repo.webhook?.status === "installed"
    ? t("repositories.modeWebhook")
    : t("repositories.modePolling");
  return t("repositories.autoOn", { mode });
}

export type RepoTableProps = {
  repos: RepoOut[];
  indexing: string[];
  selected: ReadonlySet<string>;
  onToggle: (slug: string, on: boolean) => void;
  onToggleAll: (on: boolean) => void;
  /** Undefined while the role is still loading: drawn as allowed, the API refuses. */
  canManage: boolean | undefined;
  isSuperadmin: boolean;
  /** repo slug → number of teams with a rule, only for repositories that have one. */
  restricted: ReadonlyMap<string, number>;
  editingBranch: string | null;
  onEditBranchDone: () => void;
  onAction: (a: RowAction, repo: RepoOut) => void;
  onAutoReview: (repo: RepoOut, enabled: boolean) => void;
  autoReviewPending: ReadonlySet<string>;
  onChange: () => unknown;
};

export function RepoTable(p: RepoTableProps) {
  const t = useT();
  const selectable = p.canManage !== false;
  const allOn = p.repos.length > 0 && p.repos.every((r) => p.selected.has(r.slug));
  const someOn = !allOn && p.repos.some((r) => p.selected.has(r.slug));
  const firstIndexed = p.repos.find((r) => r.indexed)?.slug ?? p.repos[0]?.slug;
  // Seven columns on desktop (six without the selection column).
  const cols = selectable ? 7 : 6;

  return (
    <div className="overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
      <Table className="table-fixed md:table-auto">
        <THead>
          <TR className="border-b border-[var(--color-border-strong)]">
            {selectable && (
              <TH className="w-10 pl-1.5 pr-0">
                {/* The label is the 24px target around the 16px box (WCAG 2.5.8). */}
                <label className="inline-grid size-6 cursor-pointer place-items-center">
                  <Checkbox
                    aria-label={t("repositories.selectAll")}
                    checked={allOn}
                    ref={(el) => { if (el) el.indeterminate = someOn; }}
                    onChange={(e) => p.onToggleAll(e.target.checked)}
                  />
                </label>
              </TH>
            )}
            <TH>{t("repositories.colRepository")}</TH>
            <TH className="hidden md:table-cell">{t("repositories.colBranch")}</TH>
            <TH className="w-24 md:w-auto">{t("repositories.colIndex")}</TH>
            <TH className="hidden md:table-cell">{t("repositories.colAutoReview")}</TH>
            <TH className="hidden md:table-cell">{t("repositories.colChecked")}</TH>
            <TH className="w-12 md:w-14 pr-2"><span className="sr-only">{t("repositories.colActions")}</span></TH>
          </TR>
        </THead>
        <TBody>
          {p.repos.map((repo) => (
            <RepoTableRow
              {...p}
              key={repo.slug}
              repo={repo}
              cols={cols}
              selectable={selectable}
              busy={p.indexing.includes(repo.slug)}
              selected={p.selected.has(repo.slug)}
              teams={p.restricted.get(repo.slug) ?? 0}
              editingBranch={p.editingBranch === repo.slug}
              tourDocs={repo.slug === firstIndexed}
            />
          ))}
        </TBody>
      </Table>
    </div>
  );
}

function RepoTableRow({
  repo, cols, selectable, busy, selected, teams, editingBranch, tourDocs,
  onToggle, canManage, isSuperadmin, onEditBranchDone, onAction, onAutoReview,
  autoReviewPending, onChange,
}: Omit<RepoTableProps, "repos" | "indexing" | "selected" | "editingBranch"> & {
  repo: RepoOut; cols: number; selectable: boolean; busy: boolean; selected: boolean;
  teams: number; editingBranch: boolean; tourDocs: boolean;
}) {
  const { t, locale } = useI18n();
  const router = useRouter();
  const view = indexView(repo, busy);
  const problem = repoProblem(repo, busy);
  const checked = agoLabel(checkedAt(repo), t);
  const branch = repo.branch || t("repositories.branchDefault");
  const auto = autoReviewText(repo, t);
  const stop = (e: React.SyntheticEvent) => e.stopPropagation();
  const desktop = useIsDesktop();
  const extra = busy || problem || editingBranch;
  const extras = !extra ? null : editingBranch ? (
    <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--color-muted-foreground)]">
      <span>{t("repositories.menuChangeBranch")}</span>
      <BranchEditor repo={repo} onChange={onChange} onClose={onEditBranchDone} defaultOpen />
    </div>
  ) : busy ? (
    <ProgressLine
      label={t("repositories.indexingProgress")}
      hint={desktop ? t("repositories.indexingDuration") : undefined}
      compact={!desktop}
    />
  ) : problem && !desktop ? (
    // One short line on a phone: the pill already says Failed, the sentence is
    // there for screen readers and the repository's own page, and the one
    // action is the fix.
    <Button
      type="button"
      variant="link"
      size="xs"
      className={cn(
        "h-auto min-h-6 gap-1 text-xs",
        problem.kind === "indexFailed" ? "text-[var(--color-destructive)]" : "text-[var(--color-warning)]",
      )}
      title={problem.detail ?? undefined}
      onClick={() => onAction(problem.kind === "indexFailed" ? "index" : "check", repo)}
    >
      <TriangleAlertIcon aria-hidden className="size-3.5" />
      <span className="sr-only">
        {problem.kind === "indexFailed" ? t("repositories.problemIndexFailed") : t("freshness.couldNotCheck")}
      </span>
      {problem.kind === "indexFailed" ? t("repositories.fixIndexAgain") : t("repositories.fixCheckAgain")}
    </Button>
  ) : problem ? (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs">
      <span
        className={cn(
          "inline-flex items-center gap-1.5 font-medium",
          problem.kind === "indexFailed"
            ? "text-[var(--color-destructive)]"
            : "text-[var(--color-warning)]",
        )}
        title={problem.detail ?? undefined}
      >
        <TriangleAlertIcon aria-hidden className="size-3.5 shrink-0" />
        {problem.kind === "indexFailed"
          ? t("repositories.problemIndexFailed")
          : t("freshness.couldNotCheck")}
      </span>
      {problem.kind === "indexFailed" ? (
        <Button type="button" variant="link" size="xs" className="h-auto min-h-6 text-xs"
          onClick={() => onAction("index", repo)}>
          {t("repositories.fixIndexAgain")}
        </Button>
      ) : (
        <>
          {desktop && (
            <Link href="/connections" className="inline-flex min-h-6 items-center text-[var(--color-foreground)] underline underline-offset-2">
              {t("repositories.fixConnection")}
            </Link>
          )}
          <Button type="button" variant="link" size="xs" className="h-auto min-h-6 text-xs"
            onClick={() => onAction("check", repo)}>
            {t("repositories.fixCheckAgain")}
          </Button>
        </>
      )}
    </div>
  ) : null;

  return (
    <Fragment>
      <TR
        data-repo={repo.slug}
        onClick={() => router.push(repoHref(repo.slug))}
        className={cn(
          "cursor-pointer",
          selected && "bg-[var(--color-selected)] hover:bg-[var(--color-selected)]",
          extras && desktop && "border-b-0",
        )}
      >
        {selectable && (
          <TD className="w-10 pl-1.5 pr-0 align-middle" onClick={stop}>
            <label className="inline-grid size-6 cursor-pointer place-items-center">
              <Checkbox
                aria-label={t("repositories.selectRow", { name: repo.full_name })}
                checked={selected}
                onChange={(e) => onToggle(repo.slug, e.target.checked)}
              />
            </label>
          </TD>
        )}
        <TD className="min-w-0 align-middle md:max-w-0 md:w-[40%]">
          <div className="flex min-w-0 items-center gap-2.5">
            <ProviderMark provider={repo.provider} t={t} />
            <div className="min-w-0">
              <div className="flex min-w-0 items-center gap-2">
                <Link
                  href={repoHref(repo.slug)}
                  onClick={stop}
                  className="min-w-0 truncate font-medium text-[var(--color-foreground)] hover:underline focus-visible:rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
                >
                  {repo.full_name}
                </Link>
                {repo.provider === "upload" && repo.upload_version != null && (
                  <Badge variant="outline" className="px-1.5 py-0 font-mono"
                    title={repo.uploaded_at ? formatWhen(repo.uploaded_at, locale) : undefined}>
                    v{repo.upload_version}
                  </Badge>
                )}
                {teams > 0 && (
                  <Badge variant="outline" className="hidden px-1.5 py-0 sm:inline-flex"
                    title={t("repositories.restrictedHint")}>
                    <LockKeyholeIcon aria-hidden />
                    {t("repositories.restrictedTeams", { count: teams })}
                  </Badge>
                )}
              </div>
              {/* The second line on a phone: what the hidden columns said. */}
              <div className="break-words font-mono text-2xs text-[var(--color-muted-foreground)] md:hidden">
                {branch} · {auto}{checked ? ` · ${checked}` : ""}
              </div>
              {extras && !desktop && (
                <div className="mt-1" onClick={stop}>{extras}</div>
              )}
            </div>
          </div>
        </TD>
        <TD className="hidden align-middle md:table-cell">
          <span className="font-mono text-xs text-[var(--color-muted-foreground)]">{branch}</span>
        </TD>
        <TD className="align-middle">
          <StatusPill status={view.status} icon label={t(view.labelKey)} />
        </TD>
        <TD className="hidden align-middle md:table-cell" onClick={stop}>
          <div className="flex items-center gap-2">
            <Switch
              checked={repo.auto_review_enabled}
              disabled={autoReviewPending.has(repo.slug)}
              onCheckedChange={(v) => onAutoReview(repo, v)}
              aria-label={t("reviews.autoReviewFor", { repo: repo.full_name || repo.slug })}
            />
            <span className="whitespace-nowrap text-xs text-[var(--color-muted-foreground)]">{auto}</span>
          </div>
        </TD>
        <TD className="hidden align-middle md:table-cell">
          <span className="font-mono text-xs text-[var(--color-muted-foreground)]"
            title={repo.last_checked_at ? formatWhen(repo.last_checked_at, locale) : undefined}>
            {checked ?? "—"}
          </span>
        </TD>
        <TD className="w-12 pr-2 text-right align-middle md:w-14" onClick={stop}>
          <RepoMenu
            repo={repo}
            indexed={repo.indexed}
            busy={busy}
            canManage={canManage}
            isSuperadmin={isSuperadmin}
            onAction={(a) => onAction(a, repo)}
            tourDocs={tourDocs}
          />
        </TD>
      </TR>
      {extras && desktop && (
        <TR
          className={cn("hover:bg-transparent", selected && "bg-[var(--color-selected)] hover:bg-[var(--color-selected)]")}
        >
          <TD colSpan={cols} className="pb-2.5 pt-0 pl-12" onClick={stop}>
            {extras}
          </TD>
        </TR>
      )}
    </Fragment>
  );
}
