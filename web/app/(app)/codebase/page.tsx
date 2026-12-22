"use client";

/**
 * Packs: the knowledge this workspace has curated for its coding agents —
 * skills to follow, API examples, checklists, notes about how other services
 * do things.
 *
 * The list is whatever the API says this person may see. A pack that is not
 * shown here is indistinguishable from one that does not exist, so the page
 * never hints at hidden ones (no counts, no "N more").
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { BookMarkedIcon, PlusIcon, SearchIcon } from "lucide-react";

import { codebaseApi, type PackOut } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { PACK_AUTHOR_ROLES, roleLabel } from "@/lib/roles";
import { usePackLimits } from "@/lib/use-pack-limits";
import { useToken } from "@/lib/use-token";
import { AudienceBadge } from "@/components/codebase/audience";
import { CreatePackDialog } from "@/components/codebase/create-pack";
import { LimitsPanel } from "@/components/codebase/limits-panel";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Tag } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { FilterBar } from "@/components/ui/filter-bar";

export default function CodebasePage() {
  const t = useT();
  const token = useToken();
  const [creating, setCreating] = useState(false);
  const [filter, setFilter] = useState("");

  const packs = useQuery({
    queryKey: ["codebase", "packs"],
    queryFn: () => codebaseApi.list(token!),
    enabled: !!token,
  });
  const canCreate = packs.data?.can_create === true;
  const all = useMemo(() => packs.data?.packs ?? [], [packs.data]);
  const needle = filter.trim().toLowerCase();
  const rows = useMemo(
    () => (needle
      ? all.filter((p) => `${p.title} ${p.slug} ${p.description}`.toLowerCase().includes(needle))
      : all),
    [all, needle],
  );
  const firstUse = packs.isSuccess && all.length === 0;

  const columns: DataTableColumn<PackOut>[] = [
    {
      id: "pack",
      header: t("codebase.pack.title"),
      priority: 1,
      link: true,
      className: "min-w-[14rem]",
      cell: (p) => (
        <span className="flex min-w-0 flex-col">
          <span className="flex min-w-0 items-center gap-2">
            <span className="truncate font-medium">{p.title}</span>
            {p.can_maintain && <Tag>{t("codebase.card.maintainer")}</Tag>}
          </span>
          <span className="truncate font-mono text-xs text-[var(--color-muted-foreground)]">{p.slug}</span>
        </span>
      ),
    },
    {
      id: "audience",
      header: t("codebase.col.audience"),
      priority: 3,
      cards: "hide",
      className: "w-44",
      cell: (p) => <AudienceBadge audience={p.audience} teamCount={p.can_maintain ? p.teams.length : undefined} />,
    },
    {
      id: "version",
      header: t("codebase.col.version"),
      priority: 2,
      mono: true,
      className: "w-32",
      cell: (p) => (p.current_version ? `v${p.current_version.number}` : t("codebase.card.noVersion")),
    },
    {
      id: "updated",
      header: t("codebase.col.updated"),
      priority: 4,
      mono: true,
      className: "w-36",
      cell: (p) => formatDate(p.updated_at),
    },
  ];

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        tour="page-codebase"
        title={t("codebase.tab.packs")}
        description={t("codebase.list.subtitle")}
        secondary={all.length > 0 ? [
          <Link key="search" href="/codebase/search?scope=packs" className={buttonVariants({ variant: "outline" })}>
            <SearchIcon />{t("codebase.searchButton")}
          </Link>,
        ] : undefined}
        primary={canCreate && !firstUse ? (
          <Button data-tour="codebase-new-pack" onClick={() => setCreating(true)}>
            <PlusIcon />{t("codebase.newPack")}
          </Button>
        ) : undefined}
        tabs={<SectionTabs set="codebase" />}
      />

      {packs.isError ? (
        <ErrorState error={packs.error} onRetry={() => void packs.refetch()} retrying={packs.isFetching} />
      ) : firstUse ? (
        <Empty canCreate={canCreate} onCreate={() => setCreating(true)} />
      ) : (
        <div className="space-y-3">
          <FilterBar search={{ value: filter, onChange: setFilter, placeholder: t("codebase.list.filter"), label: t("codebase.list.filter") }} />
          <DataTable<PackOut>
            label={t("codebase.tab.packs")}
            columns={columns}
            rows={rows}
            rowId={(p) => p.id}
            rowLabel={(p) => p.title}
            rowHref={(p) => `/codebase/packs/${p.id}`}
            loading={packs.isPending}
            filtered={needle.length > 0}
            filteredEmpty={<EmptyState variant="compact" title={t("codebase.search.noneTitle")} onClearFilters={() => setFilter("")} />}
          />
        </div>
      )}

      {/* Where the limits live until Code access has them: out of the way, and
          without a second accent button on the first screen. */}
      <LimitsDisclosure />

      <CreatePackDialog open={creating} onOpenChange={setCreating} />
    </PageShell>
  );
}

function LimitsDisclosure() {
  const t = useT();
  const { data } = usePackLimits();
  if (!data?.can_edit) return null;
  return (
    <details className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
      <summary className="cursor-pointer list-none rounded-xl px-4 py-3 text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]">
        {t("codebase.limits.title")}
      </summary>
      <div className="px-4 pb-4">
        <LimitsPanel />
      </div>
    </details>
  );
}

/** Nothing visible yet. Says what a pack is and what to do next, which differs
 *  for somebody who can create packs and somebody who can only be shown them. */
function Empty({ canCreate, onCreate }: { canCreate: boolean; onCreate: () => void }) {
  const t = useT();
  return (
    <EmptyState
      variant="first-use"
      icon={BookMarkedIcon}
      title={canCreate ? t("codebase.empty.title") : t("codebase.empty.titleReader")}
      description={canCreate ? t("codebase.empty.desc") : t("codebase.empty.descReader", {
        roles: PACK_AUTHOR_ROLES.map((r) => roleLabel(t, r)).join(", "),
      })}
      action={canCreate
        ? <Button onClick={onCreate}><PlusIcon />{t("codebase.newPack")}</Button>
        : <Link href="/settings/mcp" className={buttonVariants({ variant: "outline" })}>{t("codebase.empty.connect")}</Link>}
    >
      {canCreate && (
        <p className="text-sm">
          <Link href="/settings/mcp" className="underline underline-offset-2">{t("codebase.empty.connect")}</Link>
        </p>
      )}
    </EmptyState>
  );
}
