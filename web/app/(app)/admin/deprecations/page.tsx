"use client";

/**
 * /admin/deprecations — track deprecated symbols + scan consumers.
 * Each row is one deprecation; the scan button refreshes `consumers`
 * across every indexed repo. MCP tool `list_deprecations` exposes the
 * same data to Claude Code so it can avoid picking soon-to-be-removed
 * symbols when writing new integrations.
 *
 * One of the four routes that read as the "Rules" destination: same header,
 * kind strip and search as /admin/review-rules (see
 * `../review-rules/_components/rules-frame.tsx`).
 */

import { Suspense, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { PlusIcon, RadarIcon, TimerIcon, Trash2Icon } from "lucide-react";

import { intelApi, type Deprecation } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useCanEditPrompts } from "@/lib/use-analytics-access";
import { useT } from "@/lib/i18n";
import { PageShell } from "@/components/page-shell";
import { Tag } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { TextField } from "@/components/ui/field";
import { FormDialog } from "@/components/ui/form-dialog";
import { KeyValueList } from "@/components/ui/key-value";
import { SidePanel } from "@/components/ui/side-panel";
import { SkeletonRows } from "@/components/ui/skeleton";
import {
  PanelTitle, RulesHeader, RulesKindNav, StateToolbar, useAdminScope, useWideTable,
} from "../review-rules/_components/rules-frame";
import {
  columnsForWidth, failureText, isoDay, matchesQuery, paginate,
} from "../review-rules/_components/rules-logic";
import { useSearchSync } from "../review-rules/_components/use-search-sync";

const SCHEMA = { q: {}, open: {} } as const;
/** How many consumers a panel lists before "…and N more". */
const CONSUMERS_SHOWN = 30;

export default function DeprecationsPage() {
  // useUrlFilters reads the query string: Next wants a Suspense boundary.
  return (
    <Suspense fallback={<PageShell width="wide"><SkeletonRows rows={4} /></PageShell>}>
      <DeprecationsView />
    </Suspense>
  );
}

function DeprecationsView() {
  const token = useToken();
  const qc = useQueryClient();
  const t = useT();
  const { confirm, dialog } = useConfirm();
  const canSeeMemories = useCanEditPrompts();
  // Adding, scanning and removing are `require_admin`: nobody else is shown
  // a control whose every use is a 403.
  const canWrite = useAdminScope();
  const wide = useWideTable();
  const refusal = (e: unknown) => failureText(e, t("admin.deprecations.adminOnly"));

  const { values, set } = useUrlFilters(SCHEMA);
  const urlQuery = values.q as string;
  const openId = (values.open as string) || null;
  const [search, setSearch] = useSearchSync(urlQuery, (q) => set({ q: q || undefined }));
  const [page, setPage] = useState(0);
  const [creating, setCreating] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);

  const list = useQuery({
    queryKey: ["deprecations"],
    queryFn: () => intelApi.listDeprecations(token!),
    enabled: !!token,
  });

  const rows = useMemo(() => list.data ?? [], [list.data]);
  const visible = useMemo(
    () => rows.filter((d) =>
      matchesQuery(`${d.symbol} ${d.repo_slug} ${d.replacement ?? ""} ${d.reason}`, urlQuery)),
    [rows, urlQuery],
  );
  const shown = paginate(visible, page);

  const refresh = () => qc.invalidateQueries({ queryKey: ["deprecations"] });

  const del = useMutation({
    mutationFn: (d: Deprecation) => intelApi.deleteDeprecation(token!, d.id),
    onSuccess: (_r, d) => {
      refresh();
      if (openId === d.id) set({ open: undefined });
      toast.success(t("admin.deprecations.toastRemoved"));
    },
    onError: (e: Error) => toast.error(t("admin.deprecations.deleteFailed", { message: refusal(e) })),
  });
  const scan = useMutation({
    mutationFn: (d: Deprecation) => intelApi.scanDeprecation(token!, d.id),
    onSuccess: (r) => {
      refresh();
      toast.success(t("admin.deprecations.scanComplete", { count: r.consumers.length }));
    },
    onError: (e: Error) => toast.error(t("admin.deprecations.scanFailed", { message: refusal(e) })),
  });

  const askDelete = async (d: Deprecation) => {
    const ok = await confirm({
      title: t("admin.deprecations.confirmDelete", { symbol: d.symbol }),
      confirmLabel: t("common.delete"),
      danger: true,
    });
    if (ok) del.mutate(d);
  };

  const firstUse = !!list.data && rows.length === 0;
  const addButton = (
    <Button onClick={() => setCreating(true)}>
      <PlusIcon /> {t("admin.deprecations.addSymbol")}
    </Button>
  );
  const scanning = (d: Deprecation) => scan.isPending && scan.variables?.id === d.id;

  const columns: DataTableColumn<Deprecation>[] = columnsForWidth<DataTableColumn<Deprecation>>([
    {
      id: "symbol", header: t("admin.deprecations.symbolLabel"), priority: 1, mono: true, className: "w-full min-w-[8rem] max-w-0 xl:w-auto xl:min-w-[14rem] xl:max-w-none",
      cell: (d) => (
        <span className="block truncate font-mono text-xs font-medium xl:max-w-[28rem]" title={d.symbol}>{d.symbol}</span>
      ),
    },
    {
      id: "repo", header: t("admin.deprecations.colRepo"), priority: 3,
      cell: (d) => <span className="text-[var(--color-muted-foreground)]">{d.repo_slug}</span>,
    },
    {
      id: "replacement", header: t("admin.deprecations.replacementLabel"), priority: 5, mono: true,
      cell: (d) => d.replacement
        ? <span title={d.replacement}>{d.replacement}</span>
        : <span aria-label={t("admin.deprecations.none")} className="text-[var(--color-subtle-foreground)]">—</span>,
    },
    {
      id: "removal", header: t("admin.deprecations.colRemoval"), priority: 6, mono: true,
      cell: (d) => d.target_removal_at
        ? isoDay(d.target_removal_at)
        : <span aria-label={t("admin.deprecations.none")} className="text-[var(--color-subtle-foreground)]">—</span>,
    },
    {
      id: "consumers", header: t("admin.deprecations.colConsumers"), priority: 2, numeric: true,
      cell: (d) => (
        <span className="inline-flex items-center gap-1.5 tabular-nums">
          {d.consumers.length}
          <span className="sr-only">{t("admin.deprecations.consumersWord")}</span>
        </span>
      ),
    },
  ], wide, ["replacement", "removal"]);

  const rowMenu = (d: Deprecation): RowMenuItem[] => [
    {
      id: "scan", label: t("admin.deprecations.scanButton"), icon: <RadarIcon />,
      disabled: scanning(d), onSelect: () => scan.mutate(d),
    },
    {
      id: "delete", label: t("common.delete"), icon: <Trash2Icon />, destructive: true, separatorBefore: true,
      onSelect: () => { void askDelete(d); },
    },
  ];

  const openRow = openId ? rows.find((d) => d.id === openId) : undefined;
  const openIndex = openRow ? visible.indexOf(openRow) : -1;
  const goTo = (i: number) => {
    const d = visible[i];
    if (d) set({ open: d.id });
  };

  return (
    <PageShell width="wide">
      <RulesHeader
        current="deprecations"
        primary={canWrite && !firstUse ? addButton : undefined}
        overflow={[{ key: "help", label: t("admin.deprecations.helpTitle"), onSelect: () => setHelpOpen(true) }]}
      />

      <RulesKindNav current="deprecations" repo={null} showMemories={canSeeMemories !== false} />

      {list.data && !canWrite && (
        <Callout tone="info">{t("admin.deprecations.adminOnly")}</Callout>
      )}

      <DataTable
        label={t("admin.deprecations.title")}
        columns={columns}
        rows={shown.rows}
        rowId={(d) => d.id}
        rowLabel={(d) => d.symbol}
        onOpen={(d) => set({ open: d.id })}
        openId={openRow?.id ?? null}
        rowMenu={canWrite ? rowMenu : undefined}
        toolbar={
          <StateToolbar
            states={[]}
            search={search}
            onSearch={(v) => { setPage(0); setSearch(v); }}
            searchLabel={t("admin.deprecations.searchPlaceholder")}
          />
        }
        pagination={shown.pages > 1 ? {
          from: shown.from, to: shown.to, total: shown.total,
          hasPrevious: shown.page > 0, hasNext: shown.page < shown.pages - 1,
          onPrevious: () => setPage(shown.page - 1), onNext: () => setPage(shown.page + 1),
        } : undefined}
        loading={list.isLoading}
        error={list.error ? (
          <ErrorState error={list.error} onRetry={() => list.refetch()} retrying={list.isFetching} />
        ) : undefined}
        filtered={!firstUse}
        empty={
          <EmptyState
            variant="first-use"
            icon={TimerIcon}
            title={t("admin.deprecations.emptyTitle")}
            description={t(canWrite ? "admin.deprecations.emptyDesc" : "admin.deprecations.emptyDescReadOnly")}
            action={canWrite ? addButton : undefined}
          />
        }
        filteredEmpty={
          <EmptyState
            variant="compact"
            title={t("admin.deprecations.noMatch")}
            onClearFilters={() => { setPage(0); set({ q: undefined }); }}
          />
        }
        cardMeta={(d) => [
          <span key="r" className="font-sans">{d.repo_slug}</span>,
          d.target_removal_at
            ? <span key="d">{t("admin.deprecations.removesBadge", { date: isoDay(d.target_removal_at) })}</span>
            : null,
        ]}
      />

      {openId && (
        <DeprecationPanel
          row={openRow}
          loading={list.isLoading}
          scanning={openRow ? scanning(openRow) : false}
          onClose={() => set({ open: undefined })}
          onPrevious={openIndex > 0 ? () => goTo(openIndex - 1) : undefined}
          onNext={openIndex >= 0 && openIndex < visible.length - 1 ? () => goTo(openIndex + 1) : undefined}
          onScan={canWrite ? () => openRow && scan.mutate(openRow) : undefined}
        />
      )}

      {creating && (
        <NewDeprecationDialog
          refusal={refusal}
          onClose={() => setCreating(false)}
          onSave={async (payload) => {
            await intelApi.createDeprecation(token!, payload);
            refresh();
            toast.success(t("admin.deprecations.toastAdded"));
          }}
        />
      )}

      <Dialog open={helpOpen} onOpenChange={setHelpOpen}>
        <DialogContent className="max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{t("admin.deprecations.helpTitle")}</DialogTitle>
            <DialogDescription>{t("admin.deprecations.helpIntro")}</DialogDescription>
          </DialogHeader>
          <div className="space-y-3 text-sm">
            <div>
              <div className="mb-1 font-medium">{t("admin.deprecations.helpUsesTitle")}</div>
              <ul className="list-disc space-y-1 pl-5 text-xs text-[var(--color-muted-foreground)]">
                <li>{t("admin.deprecations.helpUse1")}</li>
                <li>{t("admin.deprecations.helpUse2")}</li>
                <li>{t("admin.deprecations.helpUse3")}</li>
              </ul>
            </div>
            <div>
              <div className="mb-1 font-medium">{t("admin.deprecations.helpFieldsTitle")}</div>
              <div className="space-y-2 text-xs">
                {([
                  ["repo_slug", "helpFieldRepo"],
                  ["symbol", "helpFieldSymbol"],
                  ["replacement", "helpFieldReplacement"],
                  ["target_removal", "helpFieldRemoval"],
                  ["reason", "helpFieldReason"],
                ] as const).map(([field, key]) => (
                  <div key={field}>
                    <code className="text-2xs">{field}</code>
                    <span className="block text-[var(--color-muted-foreground)]">
                      {t(`admin.deprecations.${key}`)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
            <p className="text-xs text-[var(--color-muted-foreground)]">
              {t("admin.deprecations.helpTip")}
            </p>
          </div>
        </DialogContent>
      </Dialog>
      {dialog}
    </PageShell>
  );
}

/** One deprecation: why, what replaces it, and who still uses it. */
function DeprecationPanel({
  row, loading, scanning, onClose, onPrevious, onNext, onScan,
}: {
  row: Deprecation | undefined;
  loading: boolean;
  scanning: boolean;
  onClose: () => void;
  onPrevious?: () => void;
  onNext?: () => void;
  /** Absent for somebody who may not scan: no Scan is drawn. */
  onScan?: () => void;
}) {
  const t = useT();
  if (!row) {
    return (
      <SidePanel
        open
        onClose={onClose}
        title={t("admin.deprecations.title")}
        state={loading ? "loading" : "notFound"}
      />
    );
  }
  return (
    <SidePanel
      open
      onClose={onClose}
      title={<PanelTitle text={row.symbol} mono />}
      onPrevious={onPrevious}
      onNext={onNext}
      footer={onScan ? (
        <div className="flex justify-end">
          <Button variant="outline" onClick={onScan} loading={scanning}>
            <RadarIcon /> {t("admin.deprecations.scanButton")}
          </Button>
        </div>
      ) : undefined}
    >
      <div className="space-y-5">
        {row.reason && <p className="text-sm">{row.reason}</p>}
        <KeyValueList
          items={[
            { key: t("admin.deprecations.colRepo"), value: row.repo_slug },
            ...(row.replacement
              ? [{ key: t("admin.deprecations.replacementLabel"), value: row.replacement, mono: true, copy: true as const }]
              : []),
            ...(row.target_removal_at
              ? [{ key: t("admin.deprecations.colRemoval"), value: isoDay(row.target_removal_at), mono: true }]
              : []),
            ...(row.last_scan_at
              ? [{ key: t("admin.deprecations.lastScan"), value: isoDay(row.last_scan_at), mono: true }]
              : []),
          ]}
        />
        <section className="space-y-2">
          <h3 className="text-xs font-medium text-[var(--color-muted-foreground)]">
            {t("admin.deprecations.consumersSummary", { count: row.consumers.length })}
          </h3>
          {row.consumers.length === 0 ? (
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.deprecations.noConsumers")}</p>
          ) : (
            <ul className="m-0 list-none space-y-1 p-0 font-mono text-xs">
              {row.consumers.slice(0, CONSUMERS_SHOWN).map((c, i) => (
                <li key={i} className="break-all">
                  <Tag className="mr-1.5 font-mono">{c.repo_slug}</Tag>
                  {c.file && <>{c.file}{c.line ? `:${c.line}` : ""}</>}
                  {c.symbol && <> — {c.symbol}</>}
                </li>
              ))}
              {row.consumers.length > CONSUMERS_SHOWN && (
                <li>{t("admin.deprecations.andMore", { count: row.consumers.length - CONSUMERS_SHOWN })}</li>
              )}
            </ul>
          )}
        </section>
      </div>
    </SidePanel>
  );
}

/** Marking a symbol as deprecated. Mounted only while open. */
function NewDeprecationDialog({
  onSave, onClose, refusal,
}: {
  onSave: (p: Partial<Deprecation>) => Promise<void>;
  onClose: () => void;
  /** The reason for a failed save; a 403 is said in words. */
  refusal: (e: unknown) => string;
}) {
  const t = useT();
  const [repo, setRepo] = useState("");
  const [sym, setSym] = useState("");
  const [reason, setReason] = useState("");
  const [repl, setRepl] = useState("");
  const [target, setTarget] = useState("");

  const create = useMutation({
    mutationFn: () => onSave({
      repo_slug: repo.trim(),
      symbol: sym.trim(),
      reason,
      replacement: repl || null,
      target_removal_at: target || null,
    }),
    onSuccess: onClose,
  });

  return (
    <FormDialog
      open
      onOpenChange={(o) => { if (!o) onClose(); }}
      size="md"
      title={t("admin.deprecations.newTitle")}
      description={t("admin.deprecations.newDesc")}
      submitLabel={t("admin.deprecations.addButton")}
      submitting={create.isPending}
      submitDisabled={!repo.trim() || !sym.trim()}
      onSubmit={() => create.mutate()}
      error={create.error ? t("admin.deprecations.createFailed", { message: refusal(create.error) }) : undefined}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField
          label={t("admin.deprecations.repoSlugLabel")}
          value={repo}
          onChange={(e) => setRepo(e.target.value)}
          placeholder="owner/repo"
        />
        <TextField
          label={t("admin.deprecations.symbolLabel")}
          value={sym}
          onChange={(e) => setSym(e.target.value)}
          placeholder={t("admin.deprecations.symbolPlaceholder")}
        />
        <TextField
          label={t("admin.deprecations.replacementLabel")}
          value={repl}
          onChange={(e) => setRepl(e.target.value)}
          placeholder="module.new_function"
          optional
        />
        <TextField
          label={t("admin.deprecations.targetRemovalShort")}
          type="date"
          value={target}
          onChange={(e) => setTarget(e.target.value)}
          optional
        />
      </div>
      <TextField
        label={t("admin.deprecations.reasonLabel")}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        placeholder={t("admin.deprecations.reasonPlaceholder")}
        optional
      />
    </FormDialog>
  );
}
