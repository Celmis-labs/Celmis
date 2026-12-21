"use client";

/**
 * /admin/audit — Operations › Audit log.
 *
 * Reads the append-only JSONL through /api/audit: model calls (mode batch,
 * qa, embedding…) and actions done through the API (mode "action": sign-ins,
 * editor calls, credential changes), with filters, paging, and a CSV export
 * carrying the same filters. Prompts and responses are never stored, only
 * their hashes (src/security/audit.py); the side panel shows those.
 *
 * Who sees what. /api/audit scopes the read the way the job queue does:
 *
 *   global admin      every record, every tenant
 *   everyone else     records whose workspace_id is their active workspace
 *
 * Records written before the field existed have no workspace, and neither
 * does work no tenant asked for (the embedder is built from settings alone).
 * Those stay global-admin-only, and this page SAYS so under the table rather
 * than leaving a silent omission — a log that quietly drops rows is worse
 * than one that refuses, because it looks complete. The server counts them
 * (`hidden_unattributed`) so the line can name a number.
 *
 * On the gate: the page draws for an owner or admin of the workspace, or a
 * global admin, because an audit row says which files went to which model and
 * what the call cost: the workspace's books rather than its status page. The
 * API enforces the same bar (`require_workspace_admin`); this only chooses
 * what to paint.
 *
 * Filters the API cannot apply. The record-type segments "Model calls" (every
 * mode but "action") and "Errors" have no server parameter, so this page
 * reads the log in chunks and keeps the matching rows (`scanPage`), takes
 * their totals from /stats, and filters the CSV the same way, so an export is
 * the list on screen in another format.
 */

import * as React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSession } from "next-auth/react";
import { toast } from "sonner";
import { DownloadIcon } from "lucide-react";

import { auditApi, downloadWithAuth, requestHeaders } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { useIsDesktop } from "@/lib/use-media-query";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { Input } from "@/components/ui/input";
import { LockedState } from "@/components/ui/locked-state";
import { SegmentedControl } from "@/components/ui/segmented-control";

import {
  ChunkCache, SEGMENTS, SINCE_PRESETS, filterCsv, formatDuration, formatTokens, formatWhen, modelModes,
  operationOptions, pageRange, sameFilterKey, scanPage, segmentCounts, segmentQuery, segmentTotals,
  sinceToFromTs, whoWhat,
  type AuditStats, type FullAuditRecord, type Segment, type Since,
} from "./audit-logic";
import { RecordPanel } from "./record-panel";

const PAGE_SIZE = 50;

type ListResponse = {
  records: FullAuditRecord[]; count: number; offset: number; limit: number;
  /** The server's own answer to "is this list the whole installation?",
   *  which beats inferring it from the session: the read is scoped by the
   *  caller's ACTIVE workspace. */
  scoped?: boolean;
};

type StatsResponse = AuditStats & {
  /** Records that matched the filter but carry no tenant; 0 for a global
   *  admin, who is hiding from nobody. */
  hidden_unattributed?: number;
  scoped?: boolean;
};

/** Where the current page starts: the server offset, and how many rows the
 *  earlier pages showed (for "51–100"). */
type Cursor = { offset: number; before: number };
const FIRST: Cursor[] = [{ offset: 0, before: 0 }];

function localDay(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export default function AuditPage() {
  const { t, locale } = useI18n();
  const token = useToken();
  const { data: session } = useSession();
  const desktop = useIsDesktop();
  // Every hook runs unconditionally, above every branch. A hook below an
  // early return has taken this app down before (React #310).
  const canManage = useCanManageWorkspace();
  const isGlobalAdmin = Boolean(session?.isAdmin);
  // Owner or admin of the workspace, or a global admin (the hook says yes for
  // one). `undefined` means the membership is still loading — draw the page
  // rather than flash a refusal at somebody who turns out to be allowed.
  const locked = canManage === false;
  // Nothing is asked of the API until the answer is known to be yes: a member
  // would only collect 403s, and "still loading" is not yes.
  const allowed = canManage === true && !!token;

  const [segment, setSegment] = React.useState<Segment>("all");
  const [modelMode, setModelMode] = React.useState("");
  const [operation, setOperation] = React.useState("");
  const [repo, setRepo] = React.useState("");
  const [since, setSince] = React.useState<Since>("");
  const [customDay, setCustomDay] = React.useState("");
  // A preset is "the last 24 hours" from the moment it was chosen, so the
  // filter (and the query key) holds still while the page is open.
  const [sinceAnchor, setSinceAnchor] = React.useState(0);
  const [today] = React.useState(() => localDay(new Date()));
  const [now] = React.useState(() => new Date());
  const [cursors, setCursors] = React.useState<Cursor[]>(FIRST);
  const [openId, setOpenId] = React.useState<string | null>(null);
  const [exporting, setExporting] = React.useState(false);

  const fromTs = sinceToFromTs(since, customDay, new Date(sinceAnchor));
  const { mode, predicate } = segmentQuery(segment, modelMode);
  const base = {
    operation: operation || undefined,
    repo: repo || undefined,
    from_ts: fromTs,
  };
  const cursor = cursors[cursors.length - 1];
  const restart = () => {
    setCursors(FIRST);
    setOpenId(null);
  };

  const facets = useQuery({
    queryKey: ["audit", "facets"],
    queryFn: () => auditApi.facets(token!),
    enabled: allowed,
  });
  const statsBase = useQuery({
    queryKey: ["audit", "stats", base, ""],
    queryFn: () => auditApi.stats(token!, base) as Promise<StatsResponse>,
    enabled: allowed,
  });
  const statsActions = useQuery({
    queryKey: ["audit", "stats", base, "action"],
    queryFn: () => auditApi.stats(token!, { ...base, mode: "action" }) as Promise<StatsResponse>,
    enabled: allowed,
  });
  const statsMode = useQuery({
    queryKey: ["audit", "stats", base, "mode", modelMode],
    queryFn: () => auditApi.stats(token!, { ...base, mode: modelMode }) as Promise<StatsResponse>,
    enabled: allowed && segment === "model" && modelMode !== "",
  });

  const stats = { base: statsBase.data, actions: statsActions.data, mode: statsMode.data };
  const counts = segmentCounts(stats);
  const totals = segmentTotals(segment, modelMode, stats);
  // The filter part of the list's key; the offset is appended. Rows of the
  // previous page stay on screen while the next page of the SAME filter
  // loads, never across a change of filter (they would be the wrong rows).
  const filterKey = ["audit", "page", segment, mode ?? "", base] as const;
  const listKey = [...filterKey, cursor.offset];
  const filterId = JSON.stringify(filterKey);
  // Chunks the scan has read, keyed by filter and offset and kept for a
  // minute, so Next continues inside the chunk the last page stopped in and
  // Previous needs no request at all.
  const chunks = React.useRef(new ChunkCache<FullAuditRecord>());
  const remaining = predicate && totals ? Math.max(0, totals.records - cursor.before) : undefined;

  const list = useQuery({
    queryKey: listKey,
    queryFn: async () => {
      let scoped: boolean | undefined;
      const page = await scanPage<FullAuditRecord>(
        async (offset, limit) => {
          const key = `${filterId}|${offset}|${limit}`;
          const hit = chunks.current.get(key);
          if (hit) return hit;
          const res = (await auditApi.list(token!, { ...base, mode, limit, offset })) as ListResponse;
          scoped ??= res.scoped;
          chunks.current.set(key, res.records);
          return res.records;
        },
        { start: cursor.offset, pageSize: PAGE_SIZE, predicate, remaining },
      );
      return { ...page, scoped, before: cursor.before };
    },
    enabled: allowed,
    // A page seen a minute ago is served from the cache (Previous).
    staleTime: 60_000,
    placeholderData: (prev, prevQuery) => (sameFilterKey(prevQuery?.queryKey, listKey) ? prev : undefined),
  });
  const rows = React.useMemo(() => list.data?.rows ?? [], [list.data]);
  // From the rows on screen, which during a page change are the last page's.
  const shownBefore = list.data?.before ?? cursor.before;
  const range = pageRange(shownBefore, rows.length, totals?.records, list.data?.more ?? false);
  // The page already holds more rows than the stats counted: they are older
  // than the log. Ask for them once per page, never in a loop, so the totals
  // line and the footer agree again.
  const qc = useQueryClient();
  const statsAskedFor = React.useRef<string | null>(null);
  const pageId = `${filterId}|${cursor.offset}`;
  React.useEffect(() => {
    if (!range.stale || statsAskedFor.current === pageId) return;
    statsAskedFor.current = pageId;
    void qc.invalidateQueries({ queryKey: ["audit", "stats"] });
  }, [range.stale, pageId, qc]);

  // Whether this list is scoped, and by how much it falls short of the whole
  // installation. Both come from the server; the session is only the fallback
  // for the moment before either query has answered.
  const scoped = list.data?.scoped ?? statsBase.data?.scoped ?? !isGlobalAdmin;
  const hiddenCount = statsBase.data?.hidden_unattributed ?? 0;

  const models = modelModes(facets.data?.modes ?? []);
  const filtered = segment !== "all" || operation !== "" || repo !== "" || since !== "";

  const clearAll = () => {
    setSegment("all");
    setModelMode("");
    setOperation("");
    setRepo("");
    setSince("");
    setCustomDay("");
    restart();
  };

  const filters: FilterDef[] = [
    {
      id: "operation",
      label: t("admin.audit.operationLabel"),
      allLabel: t("admin.audit.filter.allOperations"),
      value: operation,
      options: operationOptions(facets.data?.operations ?? []),
      onChange: (v) => { setOperation(v); restart(); },
    },
    {
      id: "repo",
      label: t("admin.audit.filter.repository"),
      allLabel: t("admin.audit.filter.allRepositories"),
      value: repo,
      options: (facets.data?.repos ?? []).map((v) => ({ value: v, label: v })),
      onChange: (v) => { setRepo(v); restart(); },
    },
    // One mode of model call, when there is more than one to tell apart.
    ...(segment === "model" && models.length > 1
      ? [{
          id: "mode",
          label: t("admin.audit.modeLabel"),
          allLabel: t("admin.audit.filter.allModes"),
          value: modelMode,
          options: models.map((m) => ({ value: m, label: m })),
          onChange: (v: string) => { setModelMode(v); restart(); },
        }]
      : []),
    {
      id: "since",
      label: t("admin.audit.since.label"),
      allLabel: t("admin.audit.since.any"),
      value: since,
      options: [
        ...SINCE_PRESETS.map((p) => ({ value: p, label: t(`admin.audit.since.${p}`) })),
        { value: "custom", label: t("admin.audit.since.custom") },
      ],
      onChange: (v) => {
        setSince(v as Since);
        setSinceAnchor(Date.now());
        restart();
      },
    },
  ];

  /** CSV, through fetch rather than a plain <a href>: /api/audit/export reads
   *  the Authorization header and the X-Workspace hint, neither of which a
   *  navigation carries. `downloadWithAuth` sends both. A segment the API
   *  cannot filter is applied to the file here, row by row, so the export is
   *  what the list shows. */
  const exportCsv = async () => {
    setExporting(true);
    const params: Record<string, string> = {
      ...(mode && { mode }), ...(operation && { operation }),
      ...(repo && { repo }), ...(fromTs && { from_ts: fromTs }),
    };
    try {
      if (!predicate) {
        await downloadWithAuth(auditApi.exportUrl(params), "audit_export.csv", token);
        return;
      }
      const resp = await fetch(auditApi.exportUrl(params), { headers: requestHeaders(token) });
      if (!resp.ok) {
        const body = await resp.text().catch(() => "");
        let detail = body;
        try {
          const parsed = JSON.parse(body);
          if (parsed && typeof parsed.detail === "string") detail = parsed.detail;
        } catch { /* not JSON — show what came back */ }
        throw new Error(detail || `${resp.status} ${resp.statusText}`);
      }
      const text = filterCsv(await resp.text(), (row) => predicate({ mode: row.mode, error: row.error }));
      const href = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
      const a = document.createElement("a");
      a.href = href;
      a.download = `audit_export_${segment}.csv`;
      a.click();
      URL.revokeObjectURL(href);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setExporting(false);
    }
  };

  const rowKey = React.useCallback(
    (r: FullAuditRecord) => `${r.request_id}@${r.timestamp}`,
    [],
  );
  const openIndex = openId == null ? -1 : rows.findIndex((r) => rowKey(r) === openId);
  const openRecord = openIndex >= 0 ? rows[openIndex] : null;

  const muted = "text-[var(--color-muted-foreground)]";
  const tight = "py-1";

  const columns: DataTableColumn<FullAuditRecord>[] = [
    {
      id: "time",
      header: t("admin.audit.colTime"),
      cell: (r) => <time dateTime={r.timestamp} className={muted}>{formatWhen(r.timestamp, now, locale)}</time>,
      mono: true,
      priority: 3,
      cards: "hide",
      className: `${tight} w-36 whitespace-nowrap`,
    },
    {
      id: "operation",
      header: t("admin.audit.colOperation"),
      // On a phone the card's first line is the time and the operation.
      cell: (r) =>
        desktop ? (
          <span className="font-mono text-xs">{r.operation}</span>
        ) : (
          <span className="font-mono text-xs">
            <span className={`mr-2 ${muted}`}>{formatWhen(r.timestamp, now, locale)}</span>
            {r.operation}
          </span>
        ),
      priority: 1,
      className: `${tight} whitespace-nowrap`,
    },
    {
      id: "who",
      header: t("admin.audit.col.who"),
      cell: (r) => <span className="block max-w-[22rem] truncate" title={whoWhat(r) || undefined}>{whoWhat(r)}</span>,
      priority: 2,
      cards: "hide",
      className: tight,
    },
    {
      id: "model",
      header: t("admin.audit.colModel"),
      cell: (r) => <span className={`block max-w-[14rem] truncate ${muted}`} title={r.model || undefined}>{r.model}</span>,
      mono: true,
      priority: 4,
      cards: "hide",
      className: tight,
    },
    ...(isGlobalAdmin
      ? [{
          id: "workspace",
          header: t("admin.audit.colWorkspace"),
          // Only a global admin is shown records from more than one tenant,
          // so only a global admin needs the column that says which one.
          cell: (r: FullAuditRecord) => (
            <span className={`block max-w-[10rem] truncate ${muted}`} title={t("admin.audit.workspaceTitle")}>
              {r.workspace_id || t("admin.audit.noWorkspace")}
            </span>
          ),
          mono: true,
          priority: 7,
          cards: "hide" as const,
          className: tight,
        }]
      : []),
    {
      id: "tokens",
      header: t("admin.audit.colTokens"),
      cell: (r) => formatTokens(r.input_tokens_estimated, r.output_tokens_estimated),
      numeric: true,
      mono: true,
      priority: 5,
      cards: "hide",
      className: `${tight} whitespace-nowrap`,
    },
    {
      id: "duration",
      header: t("admin.audit.colDuration"),
      cell: (r) => formatDuration(r.duration_ms),
      numeric: true,
      mono: true,
      priority: 6,
      cards: "hide",
      className: `${tight} whitespace-nowrap`,
    },
  ];

  const cardMeta = (r: FullAuditRecord) => {
    const parts = [r.model, formatTokens(r.input_tokens_estimated, r.output_tokens_estimated)].filter(Boolean);
    const line = parts.length ? parts.join(" · ") : whoWhat(r);
    return line ? <span className="min-w-0 truncate">{line}</span> : null;
  };

  const totalsLine = totals && (
    <p className="text-xs tabular-nums text-[var(--color-muted-foreground)]" aria-live="polite">
      {totals.tokensIn != null && totals.tokensOut != null
        ? t("admin.audit.totals", {
            records: totals.records.toLocaleString(locale),
            tokensIn: totals.tokensIn.toLocaleString(locale),
            tokensOut: totals.tokensOut.toLocaleString(locale),
          })
        : t("admin.audit.totalsRecords", { records: totals.records.toLocaleString(locale) })}
    </p>
  );

  const toolbar = (
    <div className="flex w-full flex-wrap items-start gap-2">
      <SegmentedControl
        label={t("admin.audit.segment.label")}
        tone="neutral"
        value={segment}
        onValueChange={(v) => {
          setSegment(v);
          setModelMode("");
          restart();
        }}
        // A phone gets the short labels and the small size, so the four
        // segments and their counts fit 390px without scrolling.
        size={desktop ? "default" : "sm"}
        segments={SEGMENTS.map((s) => ({
          value: s,
          label: t(desktop || s !== "model" ? `admin.audit.segment.${s}` : "admin.audit.segment.modelShort"),
          // The "All" count is the totals line's first number; a phone drops
          // it from the segment to save the width.
          count: desktop || s !== "all" ? counts[s] : undefined,
        }))}
      />
      <FilterBar className="min-w-0 flex-1 basis-72" filters={filters} onClearAll={clearAll} />
      {since === "custom" && (
        <Input
          type="date"
          aria-label={t("admin.audit.since.date")}
          value={customDay}
          max={today}
          onChange={(e) => { setCustomDay(e.target.value); restart(); }}
          className="w-full sm:w-44"
        />
      )}
      {totalsLine && <div className="flex min-h-9 items-center md:ml-auto">{totalsLine}</div>}
    </div>
  );

  const header = (
    <PageHeader
      variant="current"
      title={t("admin.audit.title")}
      description={t("admin.audit.descriptionGeneral")}
      tabs={<SectionTabs set="monitoring" />}
      secondary={locked ? undefined : [
        <Button key="csv" variant="outline" onClick={exportCsv} disabled={!allowed || exporting}>
          <DownloadIcon aria-hidden />
          {t("admin.audit.exportCsv")}
        </Button>,
      ]}
    />
  );

  if (locked) {
    return (
      <PageShell width="wide">
        {header}
        <LockedState
          title={t("admin.audit.title")}
          description={t("admin.audit.ownerOnlyWhy")}
          role={t("admin.audit.lockedRole")}
        />
      </PageShell>
    );
  }

  const scanGap = list.data && rows.length === 0 && list.data.more;

  return (
    <PageShell width="wide">
      {header}

      <div className="space-y-2">
        <DataTable<FullAuditRecord>
          label={t("admin.audit.tableLabel")}
          columns={columns}
          rows={rows}
          rowId={rowKey}
          rowLabel={(r) => `${r.operation} ${r.timestamp}`}
          onOpen={(r) => setOpenId(rowKey(r))}
          openId={openId}
          rowDetail={(r) =>
            r.error ? <span className="block truncate text-[var(--color-destructive)]" title={r.error}>{r.error}</span> : null
          }
          cardMeta={cardMeta}
          toolbar={toolbar}
          loading={list.isPending || list.isFetching}
          filtered={filtered}
          empty={<EmptyState variant="compact" title={t("admin.audit.empty")} />}
          filteredEmpty={
            scanGap ? (
              <div className="flex flex-col items-center pb-4">
                <EmptyState variant="compact" title={t("admin.audit.scanGap", { count: list.data!.read.toLocaleString(locale) })} />
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setCursors((c) => [...c, { offset: list.data!.nextOffset, before: cursor.before }])}
                >
                  {t("admin.audit.keepLooking")}
                </Button>
              </div>
            ) : (
              <EmptyState variant="compact" title={t("admin.audit.noMatches")} onClearFilters={clearAll} />
            )
          }
          error={list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} retrying={list.isFetching} /> : undefined}
          pagination={{
            from: range.from,
            to: range.to,
            total: range.total,
            hasPrevious: cursors.length > 1 && !list.isPlaceholderData,
            hasNext: range.hasNext && !list.isPlaceholderData,
            onPrevious: () => { setCursors((c) => (c.length > 1 ? c.slice(0, -1) : c)); setOpenId(null); },
            onNext: () => {
              if (!list.data) return;
              const next = { offset: list.data.nextOffset, before: cursor.before + rows.length };
              setCursors((c) => [...c, next]);
              setOpenId(null);
            },
          }}
        />
        {/* Said under the list, with a number: the rows and totals above are
            this workspace's, and a reader who takes them for the
            installation's has been misled by a page that looked complete.
            `scoped` is the server's own answer, not a guess from the session. */}
        {scoped && (
          <p className="text-xs text-[var(--color-muted-foreground)]">
            {hiddenCount > 0
              ? t("admin.audit.unattributedCount", { count: hiddenCount.toLocaleString(locale) })
              : t("admin.audit.unattributed")}
          </p>
        )}
      </div>

      <RecordPanel
        record={openRecord}
        showWorkspace={isGlobalAdmin}
        onClose={() => setOpenId(null)}
        onPrevious={openIndex > 0 ? () => setOpenId(rowKey(rows[openIndex - 1])) : undefined}
        onNext={openIndex >= 0 && openIndex < rows.length - 1 ? () => setOpenId(rowKey(rows[openIndex + 1])) : undefined}
      />
    </PageShell>
  );
}
