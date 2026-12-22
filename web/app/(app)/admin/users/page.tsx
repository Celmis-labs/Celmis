"use client";

/**
 * /admin/users — people and their workspace roles. Superadmin only.
 *
 * Memberships were always per workspace; this page shows them per PERSON, so
 * one account can be made admin of several workspaces and editor of several
 * others in one place. Every change goes through the same API rule and audit
 * row as the workspace members page (`change_membership`,
 * src/api/memberships.py) — nothing here is decided by the page itself.
 *
 * "No team access" lists the accounts whose only workspace is their own
 * personal one — however they sign in — newest first, so the superadmin can
 * add them somewhere without waiting for an access request.
 * `?filter=no-team-access` opens the page with it on.
 *
 * Deactivate / reactivate is the switch for an account (src/api/routers/
 * admin_users.py): off, it signs in nowhere and holds no seat; nothing is
 * deleted, and switching it on again needs a free seat. Both ask first.
 *
 * The list is a table; a row opens a side panel (`?open=<id>`) where the
 * person's roles are read and changed. Search, state and access narrowing
 * are in the URL.
 */

import { Suspense, useMemo, useState } from "react";
import { useSession } from "next-auth/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { adminUsersApi, ApiError, type AdminUser } from "@/lib/api";
import { SEATS_KEY } from "@/components/seats-card";
import { seatLimitCodeOf } from "@/lib/seats";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { useUrlFilters, useUrlParam } from "@/lib/use-url-filters";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar, type FilterDef } from "@/components/ui/filter-bar";
import { LockedState } from "@/components/ui/locked-state";
import { SidePanel } from "@/components/ui/side-panel";
import { StatusPill } from "@/components/ui/status";
import { formatDay } from "../_instance/format";
import { useSearchBox } from "../_instance/use-search-box";
import { UserPanelBody, methodLabel } from "./_components/user-panel";

const SCHEMA = { q: {}, filter: {}, state: {} } as const;

export default function AdminUsersPage() {
  // useSearchParams needs a Suspense boundary above it to prerender.
  return (
    <Suspense fallback={null}>
      <AdminUsersInner />
    </Suspense>
  );
}

function AdminUsersInner() {
  const { t, locale } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const { data: session } = useSession();
  const { confirm, dialog } = useConfirm();
  const { values, set, clear } = useUrlFilters(SCHEMA);
  const [openId, setOpenId] = useUrlParam("open");
  const [box, onType] = useSearchBox(values.q as string, (v) => set({ q: v }));
  const [opened, setOpened] = useState<AdminUser | null>(null);

  const query = (values.q as string).trim();
  const noTeam = values.filter === "no-team-access";
  const state = values.state as string;
  const allowed = Boolean(session?.isSuperadmin);
  const locked = Boolean(session) && !allowed;

  const users = useQuery({
    queryKey: ["admin-users", query, noTeam],
    queryFn: () => adminUsersApi.search(token!, query, noTeam),
    enabled: !!token && allowed,
    placeholderData: (prev) => prev,
  });

  const toggle = useMutation({
    mutationFn: (u: AdminUser) =>
      u.is_active ? adminUsersApi.deactivate(token!, u.id) : adminUsersApi.reactivate(token!, u.id),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["admin-users"], exact: false });
      qc.invalidateQueries({ queryKey: SEATS_KEY });
      toast.success(t(r.is_active ? "admin.users.reactivated" : "admin.users.deactivated"));
    },
    onError: (e: unknown) =>
      toast.error(
        e instanceof ApiError && seatLimitCodeOf(e.body)
          ? t("admin.users.noFreeSeat")
          : t("admin.users.error", { message: (e as Error).message }),
      ),
  });

  const askToggle = async (u: AdminUser) => {
    const ok = await confirm({
      title: t(
        u.is_active ? "admin.users.deactivateConfirm" : "admin.users.reactivateConfirm",
        { email: u.email },
      ),
      confirmLabel: t(u.is_active ? "admin.users.deactivate" : "admin.users.reactivate"),
      danger: u.is_active,
    });
    if (ok) toggle.mutate(u);
  };

  const rows = useMemo(
    () => (users.data ?? []).filter((u) =>
      state === "active" ? u.is_active : state === "inactive" ? !u.is_active : true),
    [users.data, state],
  );
  const filtered = Boolean(query || noTeam || state);

  const filters: FilterDef[] = [
    {
      id: "state",
      label: t("admin.users.colState"),
      value: state,
      options: [
        { value: "active", label: t("admin.users.stateActive") },
        { value: "inactive", label: t("admin.users.stateInactive") },
      ],
      onChange: (v) => set({ state: v }),
    },
    {
      id: "access",
      label: t("admin.users.filterAccess"),
      allLabel: t("admin.users.accessAll"),
      value: noTeam ? "no-team-access" : "",
      options: [{ value: "no-team-access", label: t("admin.users.noTeamAccess") }],
      onChange: (v) => set({ filter: v }),
    },
  ];

  const columns: DataTableColumn<AdminUser>[] = [
    {
      id: "person",
      header: t("admin.users.colPerson"),
      priority: 1,
      cell: (u) => (
        <div className={u.is_active ? "min-w-0" : "min-w-0 opacity-70"}>
          <div className="truncate font-medium">{u.name || u.email}</div>
          {u.name && <div className="truncate text-xs text-[var(--color-muted-foreground)]">{u.email}</div>}
        </div>
      ),
    },
    {
      id: "state",
      header: t("admin.users.colState"),
      priority: 2,
      className: "w-56",
      cell: (u) => (
        <span className="flex flex-wrap items-center gap-1.5">
          <StatusPill
            status={u.is_active ? "success" : "skipped"}
            icon
            label={u.is_active ? t("admin.users.stateActive") : t("admin.users.stateInactive")}
          />
          {u.is_admin && (
            <span className="rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5 text-xs">{t("admin.users.globalAdmin")}</span>
          )}
        </span>
      ),
    },
    {
      id: "workspaces",
      header: t("admin.users.colWorkspaces"),
      priority: 3,
      numeric: true,
      className: "w-32",
      cell: (u) => u.memberships,
    },
    {
      id: "signin",
      header: t("admin.users.colSignIn"),
      priority: 5,
      className: "w-40",
      cell: (u) => (
        <span className="text-[var(--color-muted-foreground)]">
          {(u.sign_in_methods ?? []).map((m) => methodLabel(t, m)).join(", ") || "—"}
        </span>
      ),
    },
    {
      id: "joined",
      header: t("admin.users.colJoined"),
      priority: 4,
      className: "w-36",
      cell: (u) => <span className="text-[var(--color-muted-foreground)]">{formatDay(u.created_at, locale)}</span>,
    },
  ];

  const open = (u: AdminUser) => {
    setOpened(u);
    setOpenId(u.id);
  };
  const rowMenu = (u: AdminUser): RowMenuItem[] => [
    { id: "open", label: t("ui.data.detail.title"), onSelect: () => open(u) },
    {
      id: "toggle",
      label: u.is_active ? t("admin.users.deactivate") : t("admin.users.reactivate"),
      destructive: u.is_active,
      separatorBefore: true,
      onSelect: () => void askToggle(u),
    },
  ];

  // The list is refetched after a switch; show the row as it is now. A person
  // that a new search has filtered out stays open from what was last seen.
  const current = openId
    ? ((users.data ?? []).find((u) => u.id === openId) ?? (opened?.id === openId ? opened : null))
    : null;
  const at = current ? rows.findIndex((u) => u.id === current.id) : -1;

  const header = (
    <PageHeader
      variant="current"
      title={t("admin.users.title")}
      description={t("admin.users.shortDescription")}
      tabs={<SectionTabs set="admin" />}
    />
  );

  if (locked) {
    return (
      <PageShell width="wide">
        {header}
        <LockedState
          title={t("admin.users.title")}
          description={t("admin.users.lockedWhat")}
          role={t("admin.users.lockedRole")}
        />
      </PageShell>
    );
  }

  return (
    <PageShell width="wide">
      {header}

      <div className="space-y-3">
        <FilterBar
          search={{ value: box, onChange: onType, placeholder: t("admin.users.searchPlaceholder") }}
          filters={filters}
          onClearAll={clear}
        />
        {noTeam && (
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("admin.users.noTeamAccessHint")}</p>
        )}
        <DataTable
          label={t("admin.users.title")}
          columns={columns}
          rows={rows}
          rowId={(u) => u.id}
          rowLabel={(u) => u.name || u.email}
          onOpen={open}
          openId={openId}
          rowMenu={rowMenu}
          cardMeta={(u) => u.email}
          loading={users.isLoading || !session}
          filtered={filtered}
          empty={<EmptyState title={t("admin.users.noResults")} />}
          filteredEmpty={<EmptyState variant="compact" title={t("admin.users.noResults")} onClearFilters={clear} />}
          error={users.isError && !users.data
            ? <ErrorState error={users.error} onRetry={() => users.refetch()} retrying={users.isFetching} />
            : undefined}
        />
      </div>

      <SidePanel
        open={Boolean(openId)}
        onClose={() => setOpenId(null)}
        title={current ? (current.name || current.email) : t("admin.users.title")}
        status={current && (
          <StatusPill
            status={current.is_active ? "success" : "skipped"}
            icon
            label={current.is_active ? t("admin.users.stateActive") : t("admin.users.stateInactive")}
          />
        )}
        state={current ? "ready" : users.isLoading || !session ? "loading" : "notFound"}
        onPrevious={at > 0 ? () => open(rows[at - 1]) : undefined}
        onNext={at >= 0 && at < rows.length - 1 ? () => open(rows[at + 1]) : undefined}
      >
        {current && (
          <UserPanelBody
            key={current.id}
            user={current}
            toggling={toggle.isPending}
            onToggleActive={() => void askToggle(current)}
          />
        )}
      </SidePanel>
      {dialog}
    </PageShell>
  );
}
