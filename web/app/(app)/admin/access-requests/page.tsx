"use client";

/**
 * /admin/access-requests — the superadmin decides who gets into which team
 * workspace. Superadmin only: not workspace admins, not other global admins.
 *
 * Approve with one or more (workspace, role) pairs — any role, the superadmin
 * grants anything — applied all or nothing by the API through the one
 * membership writer, with an audit row each (via="access_request"). Reject
 * with a reason the requester will read. Decided requests stay listed as
 * history. See src/api/routers/access_requests.py.
 *
 * A list, not a stack of forms: a request shows no form until "Review" opens
 * it in a dialog. The segments (Waiting first) carry their counts; the page
 * reads every request once and narrows it here.
 */

import { Suspense, useMemo, useState } from "react";
import Link from "next/link";
import { useSession } from "next-auth/react";
import { useQuery } from "@tanstack/react-query";

import {
  accessRequestsApi, adminUsersApi,
  type AccessRequestStatus, type AdminAccessRequest,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { useUrlFilters } from "@/lib/use-url-filters";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { LockedState } from "@/components/ui/locked-state";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusPill, type RunStatus } from "@/components/ui/status";
import { formatWhen } from "../_instance/format";
import { ReviewDialog, methodLabel } from "./_components/review-dialog";

type Filter = AccessRequestStatus | "all";
const FILTERS: Filter[] = ["pending", "approved", "rejected", "cancelled", "all"];
const SCHEMA = { status: { default: "pending" } } as const;

/** A personal workspace (slug `u-{user id}`): the API refuses to grant one,
 *  so the picker does not offer them. */
const PERSONAL_SLUG = /^u-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|master-admin)$/i;

const SEGMENT_KEY: Record<Filter, string> = {
  pending: "admin.accessRequests.segWaiting",
  approved: "admin.accessRequests.segApproved",
  rejected: "admin.accessRequests.segDeclined",
  cancelled: "admin.accessRequests.segCancelled",
  all: "admin.accessRequests.filterAll",
};
const PILL: Record<AccessRequestStatus, RunStatus> = {
  pending: "waiting",
  approved: "success",
  rejected: "skipped",
  cancelled: "skipped",
};

export default function AdminAccessRequestsPage() {
  return (
    <Suspense fallback={null}>
      <AdminAccessRequestsInner />
    </Suspense>
  );
}

function AdminAccessRequestsInner() {
  const { t, locale } = useI18n();
  const token = useToken();
  const { data: session } = useSession();
  const { values, set } = useUrlFilters(SCHEMA);
  const raw = values.status as string;
  const filter: Filter = (FILTERS as string[]).includes(raw) ? (raw as Filter) : "pending";
  const [reviewing, setReviewing] = useState<string | null>(null);
  const allowed = Boolean(session?.isSuperadmin);
  const locked = Boolean(session) && !allowed;

  const list = useQuery({
    queryKey: ["admin-access-requests", "all"],
    queryFn: () => accessRequestsApi.list(token!, "all"),
    enabled: !!token && allowed,
  });
  const workspaces = useQuery({
    queryKey: ["admin-workspaces"],
    queryFn: () => adminUsersApi.workspaces(token!),
    enabled: !!token && allowed,
  });

  const all = useMemo(() => list.data ?? [], [list.data]);
  const counts = useMemo(() => {
    const c: Record<Filter, number> = { pending: 0, approved: 0, rejected: 0, cancelled: 0, all: all.length };
    for (const r of all) c[r.status] += 1;
    return c;
  }, [all]);
  const rows = filter === "all" ? all : all.filter((r) => r.status === filter);
  const teamWorkspaces = (workspaces.data ?? []).filter((w) => !PERSONAL_SLUG.test(w.slug));
  const open = reviewing ? all.find((r) => r.id === reviewing) ?? null : null;

  const columns: DataTableColumn<AdminAccessRequest>[] = [
    {
      id: "person",
      header: t("admin.accessRequests.colPerson"),
      priority: 1,
      cell: (r) => (
        <div className="min-w-0">
          <div className="truncate font-medium">{r.name || r.email}</div>
          <div className="truncate text-xs text-[var(--color-muted-foreground)]">
            {[r.name ? r.email : "", ...r.sign_in_methods.map((m) => methodLabel(t, m)),
              !r.user_active ? t("admin.users.inactive") : ""].filter(Boolean).join(" · ")}
          </div>
        </div>
      ),
    },
    {
      id: "state",
      header: t("admin.users.colState"),
      priority: 2,
      className: "w-44",
      cell: (r) => (
        <StatusPill
          status={PILL[r.status]}
          icon
          label={t(SEGMENT_KEY[r.status])}
        />
      ),
    },
    {
      id: "asked",
      header: t("admin.accessRequests.colAsked"),
      priority: 4,
      className: "w-44",
      cell: (r) => <span className="text-[var(--color-muted-foreground)]">{formatWhen(r.created_at, locale)}</span>,
    },
    {
      id: "reason",
      header: t("admin.accessRequests.colReason"),
      priority: 3,
      cell: (r) =>
        r.comment ? (
          <span className="block max-w-[44ch] truncate" title={r.comment}>{r.comment}</span>
        ) : (
          <span className="text-[var(--color-muted-foreground)]">{t("admin.accessRequests.noComment")}</span>
        ),
    },
    {
      id: "review",
      header: t("ui.data.table.actionsColumn"),
      label: t("ui.data.table.actionsColumn"),
      priority: 6,
      cards: "hide",
      align: "end",
      className: "w-28",
      cell: (r) => (
        <Button size="sm" variant={r.status === "pending" ? "default" : "outline"} onClick={() => setReviewing(r.id)}>
          {r.status === "pending" ? t("admin.accessRequests.review") : t("ui.data.detail.title")}
        </Button>
      ),
    },
  ];

  const header = (
    <PageHeader
      variant="current"
      title={t("admin.accessRequests.title")}
      description={t("admin.accessRequests.shortDescription")}
      tabs={<SectionTabs set="admin" />}
    />
  );

  if (locked) {
    return (
      <PageShell width="wide">
        {header}
        <LockedState
          title={t("admin.accessRequests.title")}
          description={t("admin.accessRequests.lockedWhat")}
          role={t("admin.users.lockedRole")}
        />
      </PageShell>
    );
  }

  return (
    <PageShell width="wide">
      {header}

      <div className="space-y-3">
        <SegmentedControl
          value={filter}
          onValueChange={(v) => set({ status: v })}
          label={t("admin.accessRequests.filter")}
          tone="neutral"
          segments={FILTERS.map((f) => ({
            value: f,
            label: t(SEGMENT_KEY[f]),
            count: list.data ? counts[f] : undefined,
          }))}
        />
        <DataTable
          label={t("admin.accessRequests.title")}
          columns={columns}
          rows={rows}
          rowId={(r) => r.id}
          rowLabel={(r) => r.name || r.email}
          onOpen={(r) => setReviewing(r.id)}
          cardMeta={(r) => formatWhen(r.created_at, locale)}
          loading={list.isLoading || !session}
          empty={
            filter === "pending" ? (
              <EmptyState
                variant="first-use"
                title={t("admin.accessRequests.emptyWaiting")}
                description={t("admin.accessRequests.emptyWaitingHint")}
              />
            ) : (
              <EmptyState variant="compact" title={t("admin.accessRequests.empty")} />
            )
          }
          error={list.isError && !list.data
            ? <ErrorState error={list.error} onRetry={() => list.refetch()} retrying={list.isFetching} />
            : undefined}
        />
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t("admin.accessRequests.usersHint")}{" "}
          <Link href="/admin/users?filter=no-team-access" className="underline underline-offset-2">
            {t("admin.users.noTeamAccess")}
          </Link>
        </p>
      </div>

      {open && (
        <ReviewDialog
          key={open.id}
          req={open}
          workspaces={teamWorkspaces}
          onClose={() => setReviewing(null)}
        />
      )}
    </PageShell>
  );
}
