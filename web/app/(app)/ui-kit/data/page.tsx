"use client";

import * as React from "react";
import {
  CircleAlertIcon,
  FilterXIcon,
  GitPullRequestIcon,
  HandIcon,
  RotateCcwIcon,
  SearchXIcon,
  TriangleAlertIcon,
} from "lucide-react";

import { PageHeader, PageShell } from "@/components/page-shell";
import { Button } from "@/components/ui/button";
import { Tag } from "@/components/ui/badge";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { DetailRail, DetailRailSection } from "@/components/ui/detail-rail";
import { EmptyState } from "@/components/ui/empty-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { KeyValueList } from "@/components/ui/key-value";
import { SearchField } from "@/components/ui/search-field";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { SidePanel } from "@/components/ui/side-panel";
import { StatTile, StatTileGrid } from "@/components/ui/stat-tile";
import { RUN_STATUS_LABEL_KEY, StatusPill, type RunStatus } from "@/components/ui/status";
import type { SortDirection } from "@/components/ui/data-table-logic";
import { useT } from "@/lib/i18n";

/**
 * Every shared component of this group in each of its states, on fixed
 * sample data, for the screenshot tests (`e2e/visual/routes.ts`). Not linked
 * from the navigation. Sample data only: this page makes no request, and the
 * states that depend on time (the loading skeleton) are forced by props.
 */

type Run = {
  id: string;
  title: string;
  repo: string;
  status: RunStatus;
  findings: number;
  commit: string;
  finished: string;
  reason?: string;
};

const RUN_IDS = ["r1", "r2", "r3", "r4", "r5", "r6"] as const;
const REPOS = ["acme/billing-api", "acme/web-app", "acme/billing-api", "acme/infra", "acme/web-app", "acme/billing-api"];
const STATUSES: RunStatus[] = ["success", "failed", "waiting", "success", "queued", "partial"];
const FINDINGS = [3, 0, 12, 1, 0, 27];
const COMMITS = ["9f2c41a", "b7d03e8", "1a5e9c2", "c40d7b6", "e83fa10", "7d12b9f"];
const FINISHED = ["2026-12-18 14:02", "2026-12-18 13:47", "2026-12-18 11:20", "2026-12-17 18:05", "2026-12-17 16:41", "2026-12-17 09:33"];

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold">{title}</h2>
      {children}
    </section>
  );
}

export default function UiKitDataPage() {
  const t = useT();

  const runs: Run[] = React.useMemo(
    () =>
      RUN_IDS.map((id, i) => ({
        id,
        title: t(`uiKit.data.sample.pr${i + 1}`),
        repo: REPOS[i],
        status: STATUSES[i],
        findings: FINDINGS[i],
        commit: COMMITS[i],
        finished: FINISHED[i],
        reason: id === "r2" ? t("uiKit.data.sample.reason") : undefined,
      })),
    [t],
  );

  const columns: DataTableColumn<Run>[] = React.useMemo(
    () => [
      { id: "title", header: t("uiKit.data.col.title"), cell: (r) => r.title, priority: 1, link: true, className: "min-w-[14rem]" },
      { id: "repo", header: t("uiKit.data.col.repo"), cell: (r) => <span className="text-[var(--color-muted-foreground)]">{r.repo}</span>, priority: 2 },
      {
        id: "status",
        header: t("uiKit.data.col.status"),
        cell: (r) => <StatusPill status={r.status} label={t(RUN_STATUS_LABEL_KEY[r.status])} icon />,
        priority: 3,
        cards: "hide",
      },
      { id: "findings", header: t("uiKit.data.col.findings"), cell: (r) => r.findings, numeric: true, sortable: true, priority: 4, cards: "hide" },
      { id: "commit", header: t("uiKit.data.col.commit"), cell: (r) => r.commit, mono: true, priority: 5 },
      { id: "finished", header: t("uiKit.data.col.finished"), cell: (r) => r.finished, mono: true, priority: 6 },
    ],
    [t],
  );

  const noop = () => undefined;
  const menu = (r: Run): RowMenuItem[] => [
    { id: "open", label: t("uiKit.data.menu.open"), onSelect: noop },
    { id: "rerun", label: t("uiKit.data.menu.rerun"), onSelect: noop, disabled: r.status === "queued" },
    { id: "delete", label: t("uiKit.data.menu.delete"), onSelect: noop, destructive: true, separatorBefore: true },
  ];

  // Interactive demo state (everything is local; nothing leaves the page).
  const [sort, setSort] = React.useState<{ column: string; direction: SortDirection } | null>({ column: "findings", direction: "desc" });
  const sorted = React.useMemo(() => {
    if (!sort) return runs;
    const k = sort.direction === "asc" ? 1 : -1;
    return [...runs].sort((a, b) => (a.findings - b.findings) * k);
  }, [runs, sort]);

  const [search, setSearch] = React.useState("");
  const [fStatus, setFStatus] = React.useState("failed");
  const [fRepo, setFRepo] = React.useState("");
  const [fAuthor, setFAuthor] = React.useState("");
  const [fBranch, setFBranch] = React.useState("main");
  const [fSeverity, setFSeverity] = React.useState("");
  const [fLabel, setFLabel] = React.useState("");
  const [sortKey, setSortKey] = React.useState("newest");
  const [density, setDensity] = React.useState("comfortable");

  const filters: FilterDef[] = [
    {
      id: "status", label: t("uiKit.data.f.status"), value: fStatus, onChange: setFStatus,
      options: [
        { value: "success", label: t(RUN_STATUS_LABEL_KEY.success) },
        { value: "failed", label: t(RUN_STATUS_LABEL_KEY.failed) },
        { value: "waiting", label: t(RUN_STATUS_LABEL_KEY.waiting) },
      ],
    },
    {
      id: "repo", label: t("uiKit.data.f.repo"), value: fRepo, onChange: setFRepo,
      options: ["acme/billing-api", "acme/web-app", "acme/infra"].map((v) => ({ value: v, label: v })),
    },
    {
      id: "author", label: t("uiKit.data.f.author"), value: fAuthor, onChange: setFAuthor,
      options: ["alice", "bogdan", "chen"].map((v) => ({ value: v, label: v })),
    },
    {
      id: "branch", label: t("uiKit.data.f.branch"), value: fBranch, onChange: setFBranch,
      options: ["main", "release/2.4"].map((v) => ({ value: v, label: v })),
    },
    {
      id: "severity", label: t("uiKit.data.f.severity"), value: fSeverity, onChange: setFSeverity,
      options: [
        { value: "critical", label: t("uiKit.data.sev.critical") },
        { value: "error", label: t("uiKit.data.sev.error") },
        { value: "warning", label: t("uiKit.data.sev.warning") },
      ],
    },
    {
      id: "label", label: t("uiKit.data.f.label"), value: fLabel, onChange: setFLabel,
      options: ["backend", "docs"].map((v) => ({ value: v, label: v })),
    },
  ];
  const sortDef = {
    value: sortKey,
    onChange: setSortKey,
    label: t("uiKit.data.f.sort"),
    options: [
      { value: "newest", label: t("uiKit.data.sortBy.newest") },
      { value: "findings", label: t("uiKit.data.sortBy.findings") },
    ],
  };
  const viewOptions = [
    {
      id: "density", label: t("uiKit.data.view.density"), value: density, onChange: setDensity,
      options: [
        { value: "comfortable", label: t("uiKit.data.view.comfortable") },
        { value: "compact", label: t("uiKit.data.view.compact") },
      ],
    },
  ];

  const [seg, setSeg] = React.useState("open");
  const [segNeutral, setSegNeutral] = React.useState("open");
  const [segNarrow, setSegNarrow] = React.useState("review");
  const [pressed, setPressed] = React.useState<string | null>("failed");

  const retry = <Button variant="outline" size="sm"><RotateCcwIcon aria-hidden />{t("uiKit.data.sample.retry")}</Button>;

  const tableProps = {
    label: t("uiKit.data.tableLabel"),
    columns,
    rowId: (r: Run) => r.id,
    rowLabel: (r: Run) => r.title,
    rowHref: (r: Run) => `/ui-kit/data#${r.id}`,
    rowMenu: menu,
  };

  return (
    <PageShell width="wide">
      <PageHeader title={t("uiKit.data.title")} description={t("uiKit.data.description")} />
      <p className="text-sm text-muted-foreground">{t("uiKit.note")}</p>

      <Section title={t("uiKit.data.section.table")}>
        <DataTable
          {...tableProps}
          rows={sorted}
          sort={sort}
          onSortChange={setSort}
          openId="r3"
          rowDetail={(r) => (r.reason ? <span><span className="font-medium">{t("uiKit.data.sample.failedBecause")}</span> {r.reason}</span> : null)}
          toolbar={<span className="text-xs text-[var(--color-muted-foreground)]">{t("uiKit.data.toolbarSlot")}</span>}
          pagination={{ from: 1, to: 6, total: 48, hasPrevious: false, hasNext: true, onPrevious: noop, onNext: noop }}
          loadingDelayMs={0}
        />
      </Section>

      <Section title={t("uiKit.data.section.tableSelection")}>
        <DataTable
          {...tableProps}
          rows={runs}
          selectable
          initialSelectedIds={["r1", "r3", "r4"]}
          bulkActions={() => (
            <>
              <Button variant="secondary" size="sm">{t("uiKit.data.menu.rerun")}</Button>
              <Button variant="secondary" size="sm">{t("uiKit.data.bulk.dismiss")}</Button>
            </>
          )}
        />
        <DataTable {...tableProps} rows={runs.slice(0, 3)} selectable />
      </Section>

      <Section title={t("uiKit.data.section.tableGroups")}>
        <DataTable
          {...tableProps}
          rows={runs}
          groupBy={(r) => r.repo}
          groupLabel={(key) => key}
          defaultCollapsedGroups={["acme/infra"]}
        />
      </Section>

      <Section title={t("uiKit.data.section.tableLoading")}>
        <DataTable {...tableProps} rows={[]} loading loadingDelayMs={0} selectable />
      </Section>

      <Section title={t("uiKit.data.section.tableEmpty")}>
        <DataTable
          {...tableProps}
          rows={[]}
          empty={
            <EmptyState
              icon={GitPullRequestIcon}
              title={t("uiKit.data.sample.empty.title")}
              description={t("uiKit.data.sample.empty.description")}
            />
          }
        />
      </Section>

      <Section title={t("uiKit.data.section.tableFiltered")}>
        <DataTable
          {...tableProps}
          rows={[]}
          filtered
          empty={<EmptyState icon={GitPullRequestIcon} title={t("uiKit.data.sample.empty.title")} />}
          filteredEmpty={
            <EmptyState
              icon={SearchXIcon}
              title={t("uiKit.data.sample.filtered.title")}
              description={t("uiKit.data.sample.filtered.description")}
              action={<Button variant="outline" size="sm"><FilterXIcon aria-hidden />{t("uiKit.data.sample.clearFilters")}</Button>}
            />
          }
        />
      </Section>

      <Section title={t("uiKit.data.section.tableError")}>
        <DataTable
          {...tableProps}
          rows={[]}
          error={
            <EmptyState
              icon={TriangleAlertIcon}
              title={t("uiKit.data.sample.error.title")}
              description={t("uiKit.data.sample.error.description")}
              action={retry}
            />
          }
        />
      </Section>

      <Section title={t("uiKit.data.section.tableCards")}>
        <div className="max-w-sm">
          <DataTable
            {...tableProps}
            rows={runs.slice(0, 4)}
            layout="cards"
            selectable
            initialSelectedIds={["r2"]}
            bulkActions={() => <Button variant="secondary" size="sm">{t("uiKit.data.menu.rerun")}</Button>}
            rowDetail={(r) => (r.reason ? r.reason : null)}
            pagination={{ from: 1, to: 4, hasPrevious: false, hasNext: true, onPrevious: noop, onNext: noop }}
          />
        </div>
      </Section>

      <Section title={t("uiKit.data.section.filterBar")}>
        <FilterBar
          search={{ value: search, onChange: setSearch, placeholder: t("uiKit.data.searchPlaceholder"), label: t("uiKit.data.searchLabel") }}
          filters={filters}
          sort={sortDef}
          viewOptions={viewOptions}
          defaultMoreOpen
          layout="wide"
        />
        <p className="text-xs text-muted-foreground">{t("uiKit.data.section.filterBarCompact")}</p>
        <div className="max-w-sm">
          <FilterBar
            search={{ value: search, onChange: setSearch, placeholder: t("uiKit.data.searchPlaceholder"), label: t("uiKit.data.searchLabel"), shortcut: false }}
            filters={filters}
            sort={sortDef}
            layout="compact"
          />
        </div>
      </Section>

      <Section title={t("uiKit.data.section.search")}>
        <div className="grid max-w-3xl gap-3 sm:grid-cols-2">
          <SearchField value="" onChange={noop} label={t("uiKit.data.searchLabel")} placeholder={t("uiKit.data.searchPlaceholder")} shortcut={false} />
          <SearchField value="billing" onChange={noop} label={t("uiKit.data.searchLabel")} shortcut={false} />
        </div>
      </Section>

      <Section title={t("uiKit.data.section.segmented")}>
        <div className="space-y-3">
          <SegmentedControl
            label={t("uiKit.data.segLabel")}
            value={seg}
            onValueChange={setSeg}
            segments={[
              { value: "open", label: t("uiKit.data.seg.open"), count: 12 },
              { value: "fixed", label: t("uiKit.data.seg.fixed"), count: 48 },
              { value: "dismissed", label: t("uiKit.data.seg.dismissed") },
            ]}
          />
          <SegmentedControl
            tone="neutral"
            label={t("uiKit.data.segLabel")}
            value={segNeutral}
            onValueChange={setSegNeutral}
            segments={[
              { value: "open", label: t("uiKit.data.seg.open"), count: 12 },
              { value: "fixed", label: t("uiKit.data.seg.fixed"), count: 1204 },
              { value: "dismissed", label: t("uiKit.data.seg.dismissed"), count: 0 },
            ]}
          />
          <div className="max-w-[17rem]">
            <SegmentedControl
              tone="neutral"
              label={t("uiKit.data.segLabel")}
              value={segNarrow}
              onValueChange={setSegNarrow}
              segments={[
                { value: "all", label: t("uiKit.data.seg.all"), count: 140 },
                { value: "review", label: t("uiKit.data.seg.review"), count: 7 },
                { value: "open", label: t("uiKit.data.seg.open"), count: 12 },
                { value: "fixed", label: t("uiKit.data.seg.fixed"), count: 48 },
                { value: "dismissed", label: t("uiKit.data.seg.dismissed"), count: 73 },
              ]}
            />
          </div>
        </div>
      </Section>

      <Section title={t("uiKit.data.section.stats")}>
        <StatTileGrid>
          <StatTile label={t("uiKit.data.stat.open")} value="12" note={t("uiKit.data.stat.estimate")} />
          <StatTile
            label={t("uiKit.data.stat.needYou")}
            value="3"
            status={{ icon: HandIcon, word: t("uiKit.data.stat.actionNeeded") }}
            tone="warning"
            pressed={pressed === "waiting"}
            onPress={() => setPressed(pressed === "waiting" ? null : "waiting")}
          />
          <StatTile
            label={t("uiKit.data.stat.failed")}
            value="5"
            status={{ icon: CircleAlertIcon, word: t("uiKit.data.stat.worse") }}
            tone="danger"
            pressed={pressed === "failed"}
            onPress={() => setPressed(pressed === "failed" ? null : "failed")}
          />
          <StatTile label={t("uiKit.data.stat.cost")} value="$1,204" stale />
        </StatTileGrid>
        <StatTileGrid>
          <StatTile label={t("uiKit.data.stat.open")} value="" loading />
          <StatTile label={t("uiKit.data.stat.failed")} value="" loading onPress={noop} pressed={false} />
        </StatTileGrid>
      </Section>

      <Section title={t("uiKit.data.section.tags")}>
        <div className="flex flex-wrap items-center gap-2">
          <Tag>{t("uiKit.data.tag.workspace")}</Tag>
          <Tag>{t("uiKit.data.tag.optional")}</Tag>
          <Tag>{t("uiKit.data.tag.paused")}</Tag>
          <Tag>{t("uiKit.data.tag.restricted")}</Tag>
        </div>
      </Section>

      <Section title={t("uiKit.data.section.keyValue")}>
        <div className="grid max-w-3xl gap-6 sm:grid-cols-2">
          <KeyValueList
            items={[
              { key: t("uiKit.data.kv.repo"), value: "acme/billing-api" },
              { key: t("uiKit.data.kv.status"), value: <StatusPill status="failed" label={t(RUN_STATUS_LABEL_KEY.failed)} icon /> },
              { key: t("uiKit.data.kv.author"), value: <a href="#alice" className="text-[var(--color-primary)] underline-offset-4 hover:underline">alice</a> },
              { key: t("uiKit.data.kv.started"), value: "2026-12-18 13:41" },
            ]}
          />
          <KeyValueList
            initialCopied={t("uiKit.data.kv.run")}
            items={[
              { key: t("uiKit.data.kv.commit"), value: "9f2c41a7d03e8b1c", mono: true, copy: true },
              { key: t("uiKit.data.kv.run"), value: "run_01HZX4Q8K2M9", mono: true, copy: true },
              { key: t("uiKit.data.kv.path"), value: "services/billing/src/ledger/reconcile.py", mono: true },
            ]}
          />
        </div>
      </Section>

      <Section title={t("uiKit.data.section.detailRail")}>
        <div className="flex flex-col gap-4 lg:flex-row lg:gap-8">
          <div className="min-w-0 flex-1 rounded-xl border border-[var(--color-border)] p-4 text-sm text-muted-foreground">
            {t("uiKit.data.railMain")}
          </div>
          <DetailRail defaultOpen>
            <DetailRailSection title={t("uiKit.data.rail.about")}>
              <KeyValueList
                items={[
                  { key: t("uiKit.data.kv.repo"), value: "acme/billing-api" },
                  { key: t("uiKit.data.kv.commit"), value: "9f2c41a", mono: true, copy: true },
                  { key: t("uiKit.data.kv.status"), value: <StatusPill status="success" label={t(RUN_STATUS_LABEL_KEY.success)} icon /> },
                ]}
              />
            </DetailRailSection>
            <DetailRailSection title={t("uiKit.data.rail.tags")}>
              <div className="flex flex-wrap gap-1.5">
                <Tag>{t("uiKit.data.tag.workspace")}</Tag>
                <Tag>{t("uiKit.data.tag.optional")}</Tag>
              </div>
            </DetailRailSection>
          </DetailRail>
        </div>
        <p className="text-xs text-muted-foreground">{t("uiKit.data.railCollapsed")}</p>
        <div className="max-w-sm">
          <DetailRail>
            <DetailRailSection title={t("uiKit.data.rail.about")}>
              <KeyValueList items={[{ key: t("uiKit.data.kv.repo"), value: "acme/billing-api" }]} />
            </DetailRailSection>
          </DetailRail>
        </div>
      </Section>

      <Section title={t("uiKit.data.section.sidePanel")}>
        <div className="grid gap-6 lg:grid-cols-2">
          <SidePanel
            placement="inline"
            open
            onClose={noop}
            title={runs[2].title}
            status={<StatusPill status="waiting" label={t(RUN_STATUS_LABEL_KEY.waiting)} icon />}
            onPrevious={noop}
            onNext={noop}
            footer={<Button size="sm">{t("uiKit.data.menu.rerun")}</Button>}
          >
            <KeyValueList
              items={[
                { key: t("uiKit.data.kv.repo"), value: "acme/billing-api" },
                { key: t("uiKit.data.kv.commit"), value: "1a5e9c2", mono: true, copy: true },
                { key: t("uiKit.data.kv.started"), value: "2026-12-18 11:02" },
              ]}
            />
            <p className="mt-4 text-sm text-muted-foreground">{t("uiKit.data.panelBody")}</p>
          </SidePanel>
          <SidePanel placement="inline" open onClose={noop} title={runs[0].title} state="loading" />
          <SidePanel placement="inline" open onClose={noop} title={runs[1].title} state="error" />
          <SidePanel placement="inline" open onClose={noop} title={t("uiKit.data.panelNotFoundTitle")} state="notFound" />
        </div>
      </Section>
    </PageShell>
  );
}
