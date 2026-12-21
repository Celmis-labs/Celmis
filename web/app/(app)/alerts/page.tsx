"use client";

/**
 * /alerts — Operations › Alerts: what monitoring sent, for whoever is on call.
 *
 * The list is the page. A row opens a side panel (its id is in the URL, so an
 * alert can be linked) with "Fix from here", which hands the alert to a new
 * session, and Acknowledge / Mark fixed. Everything about connecting
 * monitoring (the ingest URL and the instructions) lives in the "Connect
 * monitoring" dialog: the header's primary action while nothing has arrived,
 * the overflow menu afterwards.
 */

import * as React from "react";
import { Suspense } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { BellRingIcon, CheckIcon, PlugIcon } from "lucide-react";

import { alertsApi, type IncomingAlert } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { relativeTime } from "@/lib/review-stages";
import { useToken } from "@/lib/use-token";
import { useUrlFilters, useUrlParam } from "@/lib/use-url-filters";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button } from "@/components/ui/button";
import { CodeBlock } from "@/components/ui/code-block";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Skeleton } from "@/components/ui/skeleton";
import { SEVERITIES } from "@/components/ui/status";

import {
  ALERT_FILTERS, ALERT_VIEWS, NO_REPO, OPEN_PARAM, curlExample, fixFromHereHref, formatWhen, isNarrowed,
  neighbours, repoChoices, toView, viewCounts, visibleAlerts, type AlertView,
} from "./alerts-logic";
import {
  AlertPanel, AlertSeverityBadge, AlertStatePill, SEVERITY_LABEL_KEY, STATE_LABEL_KEY,
} from "./alert-panel";
import { ConnectMonitoringDialog, INGEST_KEY } from "./connect-monitoring";

const VIEW_LABEL_KEY: Record<AlertView, string> = {
  new: "alerts.view.new",
  acked: "alerts.view.acked",
  fixed: "alerts.view.fixed",
  all: "alerts.view.all",
};

const VIEW_EMPTY_KEY: Record<AlertView, string> = {
  new: "alerts.viewEmpty.new",
  acked: "alerts.viewEmpty.acked",
  fixed: "alerts.viewEmpty.fixed",
  all: "alerts.viewEmpty.all",
};

export default function AlertsPage() {
  // useSearchParams (inside the URL hooks) needs a Suspense boundary.
  return (
    <Suspense fallback={null}>
      <AlertsView />
    </Suspense>
  );
}

function AlertsView() {
  const { t, locale } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const router = useRouter();
  const canManage = useCanManageWorkspace();
  const [connectOpen, setConnectOpen] = React.useState(false);

  const url = useUrlFilters(ALERT_FILTERS);
  const [openId, setOpenId] = useUrlParam(OPEN_PARAM);
  const filter = {
    view: toView(String(url.values.view)),
    q: String(url.values.q),
    severity: String(url.values.severity),
    repo: String(url.values.repo),
  };

  const alerts = useQuery({
    queryKey: ["alerts"],
    queryFn: () => alertsApi.list(token!),
    enabled: !!token,
    refetchInterval: 30_000,
  });
  const all = React.useMemo(() => alerts.data ?? [], [alerts.data]);
  const noneYet = alerts.isSuccess && all.length === 0;

  // Only while nothing has arrived, and only for someone allowed to see it:
  // whether an ingest URL exists tells "not connected" from "nothing sent yet".
  // The URL itself is not shown here.
  const ingest = useQuery({
    queryKey: INGEST_KEY,
    queryFn: () => alertsApi.ingestToken(token!),
    enabled: !!token && noneYet && canManage === true,
    retry: false,
  });

  const patch = useMutation({
    mutationFn: ({ id, status }: { id: string; status: "acked" | "fixed" }) =>
      alertsApi.patch(token!, id, { status }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["alerts"] }),
    onError: (e) => toast.error((e as Error).message),
  });
  const setStatus = (a: IncomingAlert, status: "acked" | "fixed") => patch.mutate({ id: a.id, status });

  const rows = visibleAlerts(all, filter);
  const counts = viewCounts(all, filter);
  const narrowed = isNarrowed(filter);
  const { repos, hasNone } = repoChoices(all);

  const openAlert = openId ? all.find((a) => a.id === openId) : undefined;
  const { previous, next } = neighbours(rows, openId);
  const panelState = openAlert ? "ready" : alerts.isPending ? "loading" : alerts.isError ? "error" : "notFound";

  const connectLabel = t("alerts.connect.title");
  const openConnect = () => setConnectOpen(true);

  const columns: DataTableColumn<IncomingAlert>[] = [
    {
      id: "severity", header: t("alerts.col.severity"), priority: 3, cards: "hide", className: "w-28",
      cell: (a) => <AlertSeverityBadge severity={a.severity} />,
    },
    {
      id: "title", header: t("alerts.col.alert"), priority: 1,
      cell: (a) => <span className="block max-w-[36rem] truncate font-medium" title={a.title}>{a.title}</span>,
    },
    {
      id: "repo", header: t("alerts.col.repo"), priority: 2, cards: "hide", mono: true,
      cell: (a) =>
        a.repo_hint ? (
          <span title={a.repo_hint} className="block max-w-xs truncate whitespace-nowrap">{a.repo_hint}</span>
        ) : (
          <span className="text-[var(--color-muted-foreground)]">—</span>
        ),
    },
    {
      id: "received", header: t("alerts.col.received"), priority: 4, cards: "hide", className: "w-32",
      cell: (a) => (
        <time dateTime={a.created_at} title={formatWhen(a.created_at, locale)} className="whitespace-nowrap text-[var(--color-muted-foreground)]">
          {relativeTime(a.created_at, locale)}
        </time>
      ),
    },
    {
      id: "state", header: t("alerts.col.state"), priority: 5, cards: "hide", className: "w-36",
      cell: (a) => <AlertStatePill status={a.status} />,
    },
  ];

  const rowMenu = (a: IncomingAlert): RowMenuItem[] => {
    const items: RowMenuItem[] = [{ id: "open", label: t("alerts.open"), onSelect: () => setOpenId(a.id) }];
    if (a.status !== "fixed") {
      items.push({ id: "fix", label: t("alerts.fixFromHere"), onSelect: () => router.push(fixFromHereHref(a)) });
    }
    if (a.status === "new") items.push({ id: "ack", label: t("alerts.ack"), onSelect: () => setStatus(a, "acked") });
    if (a.status !== "fixed") {
      items.push({ id: "fixed", label: t("alerts.markFixed"), icon: <CheckIcon aria-hidden />, onSelect: () => setStatus(a, "fixed") });
    }
    return items;
  };

  const filters: FilterDef[] = [
    {
      id: "severity", label: t("alerts.col.severity"), value: filter.severity,
      onChange: (v) => url.set({ severity: v || undefined }),
      options: SEVERITIES.map((s) => ({ value: s, label: t(SEVERITY_LABEL_KEY[s]) })),
    },
    {
      id: "repo", label: t("alerts.col.repo"), value: filter.repo,
      onChange: (v) => url.set({ repo: v || undefined }),
      options: [
        ...repos.map((r) => ({ value: r, label: r })),
        ...(hasNone ? [{ value: NO_REPO, label: t("alerts.noRepo") }] : []),
      ],
    },
  ];

  let body: React.ReactNode;
  if (noneYet) {
    body = (
      <NothingYet
        canManage={canManage}
        connected={canManage === true ? (ingest.isSuccess ? !!ingest.data : undefined) : undefined}
        checking={canManage === true && ingest.isPending}
        onConnect={openConnect}
      />
    );
  } else {
    body = (
      <div className="space-y-3">
        {!alerts.isError && (
          <div className="flex flex-wrap items-start gap-2">
            <SegmentedControl
              label={t("alerts.view.label")}
              semantics="tabs"
              tone="neutral"
              value={filter.view}
              onValueChange={(v) => url.set({ view: v })}
              segments={ALERT_VIEWS.map((v) => ({
                value: v,
                label: t(VIEW_LABEL_KEY[v]),
                count: alerts.isSuccess ? counts[v] : undefined,
              }))}
            />
            <FilterBar
              className="min-w-0 flex-1 basis-80"
              search={{
                value: filter.q,
                onChange: (v) => url.set({ q: v || undefined }),
                placeholder: t("alerts.search"),
                label: t("alerts.search"),
                shortcut: true,
              }}
              filters={filters}
              onClearAll={() => url.set({ q: undefined, severity: undefined, repo: undefined })}
            />
          </div>
        )}
        <DataTable
          label={t("alerts.title")}
          columns={columns}
          rows={rows}
          rowId={(a) => a.id}
          rowLabel={(a) => a.title}
          onOpen={(a) => setOpenId(a.id)}
          openId={openId}
          rowMenu={rowMenu}
          cardMeta={(a) => (
            <>
              <AlertSeverityBadge severity={a.severity} />
              <span className="min-w-0 truncate">{a.repo_hint ?? t("alerts.noRepo")}</span>
              <span>{relativeTime(a.created_at, locale)}</span>
              <span>{t(STATE_LABEL_KEY[a.status])}</span>
            </>
          )}
          loading={alerts.isPending}
          error={alerts.isError ? (
            <ErrorState error={alerts.error} onRetry={() => void alerts.refetch()} retrying={alerts.isFetching} />
          ) : undefined}
          filtered={narrowed}
          empty={<EmptyState variant="compact" title={t(VIEW_EMPTY_KEY[filter.view])} />}
          filteredEmpty={
            <EmptyState
              variant="compact"
              title={t("alerts.filteredEmpty")}
              onClearFilters={() => url.set({ q: undefined, severity: undefined, repo: undefined })}
            />
          }
        />
      </div>
    );
  }

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        tour="page-alerts"
        title={t("alerts.title")}
        description={t("alerts.subtitle")}
        tabs={<SectionTabs set="monitoring" />}
        primary={noneYet ? (
          <Button onClick={openConnect}>
            <PlugIcon aria-hidden /> {connectLabel}
          </Button>
        ) : undefined}
        overflow={noneYet ? undefined : [{ key: "connect", label: connectLabel, onSelect: openConnect }]}
      />

      {body}

      <ConnectMonitoringDialog open={connectOpen} onOpenChange={setConnectOpen} canManage={canManage} />

      <AlertPanel
        open={!!openId}
        alert={openAlert}
        state={panelState}
        error={alerts.error}
        onRetry={() => void alerts.refetch()}
        onClose={() => setOpenId(null)}
        onPrevious={previous ? () => setOpenId(previous.id) : undefined}
        onNext={next ? () => setOpenId(next.id) : undefined}
        onSetStatus={setStatus}
        pendingStatus={patch.isPending && patch.variables?.id === openId ? patch.variables.status : null}
      />
    </PageShell>
  );
}

/** The page before the first alert: not connected, or connected and quiet. */
function NothingYet({
  canManage,
  connected,
  checking,
  onConnect,
}: {
  canManage: boolean | undefined;
  /** Known only to a workspace administrator; `undefined` otherwise. */
  connected: boolean | undefined;
  checking: boolean;
  onConnect: () => void;
}) {
  const { t } = useI18n();
  if (checking) {
    return (
      <div role="status">
        <span className="sr-only">{t("common.loading")}</span>
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  if (connected) {
    return (
      <EmptyState
        variant="first-use"
        title={t("alerts.nothingYet.connectedTitle")}
        description={t("alerts.nothingYet.connectedBody")}
      >
        <CodeBlock code={curlExample(null)} label={t("alerts.connect.curlLabel")} className="w-full text-left" />
      </EmptyState>
    );
  }

  return (
    <EmptyState
      variant="first-use"
      icon={BellRingIcon}
      title={t("alerts.nothingYet.title")}
      description={t(canManage === false ? "alerts.nothingYet.memberBody" : "alerts.nothingYet.body")}
      action={
        <Button variant="outline" onClick={onConnect}>
          {t("alerts.connect.title")}
        </Button>
      }
    />
  );
}
