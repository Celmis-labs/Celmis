"use client";

/**
 * /admin/health — what the product depends on, and whether it answers.
 * One table of every integration the health endpoint returns (git
 * connections, LLM keys, Qdrant, MCP sources, notification channels, job
 * queue), grouped by kind, with the worst state stated at the top. It
 * refreshes every 30 seconds. Resource history sits under it.
 *
 * The edition and seats cards are still here, at the bottom: they move to the
 * licence page together with that page (S5, "Blocks that move between pages").
 */

import { useState } from "react";
import { toast } from "sonner";
import { useQuery } from "@tanstack/react-query";
import { DownloadIcon } from "lucide-react";

import { downloadWithAuth, integrationsHealthApi, opsApi, type IntegrationCard, type ResourceSampleOut } from "@/lib/api";
import { AdminGate } from "@/components/admin-gate";
import { EditionCard } from "@/components/edition-card";
import { SeatsCard } from "@/components/seats-card";
import { formatClock } from "@/components/log-viewer-logic";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusPill, type RunStatus } from "@/components/ui/status";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { healthTone, summarize, type HealthTone } from "./health-logic";

/** status slug → i18n key; unknown statuses fall back to the raw slug. */
const STATUS_KEY: Record<string, string> = {
  connected: "admin.health.status.connected",
  not_configured: "admin.health.status.not_configured",
  degraded: "admin.health.status.degraded",
  unreachable: "admin.health.status.unreachable",
  healthy: "admin.health.status.healthy",
  error: "admin.health.status.error",
  configured: "admin.health.status.configured",
  enabled: "admin.health.status.enabled",
  disabled: "admin.health.status.disabled",
};

const KIND_KEY: Record<string, string> = {
  git: "admin.health.kindGit",
  llm: "admin.health.kindLlm",
  vector: "admin.health.kindVector",
  mcp: "admin.health.kindMcp",
  notification: "admin.health.kindNotification",
  queue: "admin.health.kindQueue",
};

const PILL: Record<Exclude<HealthTone, "setting">, RunStatus> = {
  ok: "success",
  partial: "partial",
  failed: "failed",
};

export default function HealthPage() {
  const token = useToken();
  const { t, locale } = useI18n();
  const q = useQuery({
    queryKey: ["integrations-health"],
    queryFn: () => integrationsHealthApi.get(token!),
    enabled: !!token,
    refetchInterval: 30_000,
  });

  const cards: IntegrationCard[] = q.data?.cards ?? [];
  const sum = summarize(cards);
  // Two cards can share kind and name: the position keeps their ids apart.
  const cardIndex = new Map(cards.map((c, i) => [c, i] as const));
  const updated = q.dataUpdatedAt ? formatClock(new Date(q.dataUpdatedAt).toISOString(), locale) : "";

  const columns: DataTableColumn<IntegrationCard>[] = [
    { id: "name", header: t("admin.health.colName"), priority: 1, cell: (c) => <span className="font-medium">{c.name}</span> },
    {
      id: "state",
      header: t("admin.health.colState"),
      priority: 2,
      className: "w-44",
      cell: (c) => {
        const word = STATUS_KEY[c.status] ? t(STATUS_KEY[c.status]) : c.status;
        const tone = healthTone(c.status);
        return tone === "setting" ? (
          <span className="text-[var(--color-muted-foreground)]">{word}</span>
        ) : (
          <StatusPill status={PILL[tone]} label={word} icon />
        );
      },
    },
    {
      id: "detail",
      header: t("admin.health.colDetail"),
      priority: 3,
      cell: (c) => (
        <span className="block max-w-[48ch] truncate text-[var(--color-muted-foreground)]" title={c.detail}>
          {c.detail || "—"}
        </span>
      ),
    },
  ];

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={t("admin.health.heading")}
        description={t("admin.health.shortDescription")}
        tabs={<SectionTabs set="admin" />}
      />
      <AdminGate look="locked" title={t("admin.health.heading")} description={t("admin.health.lockedWhat")}>
        <div className="space-y-6">
          {q.data && (
            <div className="space-y-2">
              <Callout
                variant="soft"
                tone={sum.failed > 0 ? "danger" : sum.degraded > 0 ? "warning" : "success"}
              >
                {sum.failed + sum.degraded > 0
                  ? t("admin.health.summaryAttention", { attention: sum.failed + sum.degraded, count: sum.total })
                  : t("admin.health.summaryOk", { count: sum.total })}
              </Callout>
              {q.isError && (
                <Callout variant="soft" tone="warning">
                  {t("admin.health.stale", { time: updated })}
                </Callout>
              )}
              <p className="text-right text-xs text-[var(--color-muted-foreground)]">
                {t("admin.health.updatedAt", { time: updated })}
              </p>
            </div>
          )}

          <DataTable
            label={t("admin.health.heading")}
            columns={columns}
            rows={cards}
            rowId={(c) => `${c.kind}:${c.name}:${cardIndex.get(c) ?? 0}`}
            rowLabel={(c) => c.name}
            cardMeta={(c) => c.detail}
            groupBy={(c) => c.kind}
            groupLabel={(kind, rows) => `${KIND_KEY[kind] ? t(KIND_KEY[kind]) : kind} (${rows.length})`}
            loading={q.isLoading}
            empty={<EmptyState title={t("admin.health.empty")} />}
            error={q.isError && !q.data
              ? <ErrorState error={q.error} onRetry={() => q.refetch()} retrying={q.isFetching} />
              : undefined}
          />

          <ResourceHistory />

          <section aria-labelledby="health-licence" className="space-y-3">
            <h2 id="health-licence" className="text-base font-semibold tracking-tight">
              {t("admin.health.licenceHeading")}
            </h2>
            <EditionCard />
            <SeatsCard />
          </section>
        </div>
      </AdminGate>
    </PageShell>
  );
}


// ─── Resource history (sampler) ─────────────────────────────────────

function Spark({ data, color, label }: { data: number[]; color: string; label: string }) {
  if (data.length < 2) return <span className="text-xs text-[var(--color-muted-foreground)]">—</span>;
  const max = Math.max(...data, 1);
  const pts = data.map((v, i) =>
    `${(i / (data.length - 1)) * 100},${30 - (v / max) * 28}`).join(" ");
  return (
    <svg viewBox="0 0 100 30" preserveAspectRatio="none" role="img" aria-label={label} className="h-8 w-full">
      <polyline points={pts} fill="none" stroke={color} strokeWidth="1.5"
        vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function ResourceHistory() {
  const token = useToken();
  const [csvBusy, setCsvBusy] = useState(false);
  const { t } = useI18n();
  const [hours, setHours] = useState("24");
  const q = useQuery({
    queryKey: ["ops-metrics", hours],
    queryFn: () => opsApi.metrics(token!, Number(hours)),
    enabled: !!token,
    refetchInterval: 60_000,
  });
  const s = q.data?.samples ?? [];
  const a = q.data?.aggregates ?? {};
  const series = (f: keyof ResourceSampleOut) => s.map((r) => Number(r[f]) || 0);

  const rows: Array<{ key: string; label: string; unit: string; total?: boolean }> = [
    { key: "cpu_pct", label: t("admin.health.rhCpu"), unit: "%" },
    { key: "rss_mb", label: t("admin.health.rhRss"), unit: "MB" },
    { key: "sys_mem_pct", label: t("admin.health.rhSysMem"), unit: "%" },
    { key: "reviews_running", label: t("admin.health.rhReviews"), unit: "" },
    { key: "jobs_running", label: t("admin.health.rhJobs"), unit: "" },
    { key: "agent_sessions_running", label: t("admin.health.rhAgents"), unit: "" },
    { key: "llm_calls", label: t("admin.health.rhLlmCalls"), unit: "", total: true },
    { key: "llm_tokens_out", label: t("admin.health.rhTokensOut"), unit: "", total: true },
    { key: "http_requests", label: t("admin.health.rhHttp"), unit: "", total: true },
  ];
  const figures = (r: (typeof rows)[number]) =>
    r.total
      ? `Σ ${a[r.key]?.total ?? 0}`
      : `avg ${a[r.key]?.avg ?? 0}${r.unit} · max ${a[r.key]?.max ?? 0}${r.unit}`;

  return (
    <section aria-labelledby="health-history" className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h2 id="health-history" className="text-base font-semibold tracking-tight">
            {t("admin.health.rhTitle")}
          </h2>
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.health.rhDesc")}</p>
        </div>
        <div className="flex items-center gap-2">
          <Select
            className="w-28"
            value={hours}
            onChange={setHours}
            options={[
              { value: "1", label: "1h" }, { value: "6", label: "6h" },
              { value: "24", label: "24h" }, { value: "72", label: "3d" },
              { value: "168", label: "7d" },
            ]}
          />
          {/* A browser navigation carries no Authorization header, so this
              used to download a file containing
              {"detail":"Missing or invalid Authorization header"} under a
              button labelled CSV. Exactly the bug already found and fixed
              for the audit export next door — the fix was never applied
              here. `downloadWithAuth` sends the token and the workspace
              hint and saves the real file. */}
          <Button
            variant="outline"
            disabled={csvBusy}
            onClick={async () => {
              setCsvBusy(true);
              try {
                await downloadWithAuth(
                  opsApi.csvUrl(Number(hours)),
                  `celmis-resources-${hours}h.csv`,
                  token,
                );
              } catch (e) {
                toast.error((e as Error).message);
              } finally {
                setCsvBusy(false);
              }
            }}
          >
            <DownloadIcon aria-hidden /> CSV
          </Button>
        </div>
      </div>

      {q.isError && !q.data ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} retrying={q.isFetching} />
      ) : q.isLoading ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {rows.map((r) => <Skeleton key={r.key} className="h-20 rounded-lg" />)}
        </div>
      ) : s.length === 0 ? (
        <EmptyState variant="compact" title={t("admin.health.rhEmpty")} />
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {rows.map((r) => (
            <li
              key={r.key}
              className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-3"
            >
              <div className="flex items-baseline justify-between gap-2 text-xs">
                <span className="font-medium text-[var(--color-foreground)]">{r.label}</span>
                <span className="tabular-nums text-[var(--color-muted-foreground)]">{figures(r)}</span>
              </div>
              <Spark
                data={series(r.key as keyof ResourceSampleOut)}
                color="var(--color-primary)"
                label={`${r.label}: ${figures(r)}`}
              />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
