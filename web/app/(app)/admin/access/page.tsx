"use client";

/**
 * /admin/access — Code access: what each team may LEARN about a repository.
 *
 * Fine-grained *research* access (Stage 22): what a team may learn about a repo
 * through Q&A / graph / vector search, down to individual paths. Enforced
 * identically across the interface, the REST API and editor (MCP) access.
 * Distinct from /admin/teams, which governs PR-review permission.
 *
 *   visibility: none | metadata (structure only) | code (full code)
 *   deny_globs: paths always hidden (creds / crypto / db) — win over allow
 *   allow_globs: if set, an allow-list (deny still subtracts)
 *
 * One rule per team and repository. A repository with no rule and no team grant
 * is seen by administrators only; the notice says how many there are.
 *
 * Only owners and admins of the workspace (or a global admin) make and read the
 * rules here (`require_workspace_admin` on every write and on /unruled). Anybody
 * else is told whom to ask, and the page asks the API nothing it would refuse.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { PencilIcon, PlusIcon, Trash2Icon, PlusCircleIcon } from "lucide-react";

import { api, accessApi, teamsApi, type RepoOut } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { useWorkspaceManageState } from "@/lib/use-workspace-role";
import { LimitsPanel } from "@/components/codebase/limits-panel";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { useUiVersion } from "@/components/ui-version";
import { Button } from "@/components/ui/button";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { LockedState } from "@/components/ui/locked-state";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusPill } from "@/components/ui/status";
import {
  EMPTY_RULE, formOf, repoLabel, seesStatus, sortRules, unruledRows, type CodeAccessRow, type RuleForm,
} from "./_components/access-model";
import { RuleDialog } from "./_components/rule-dialog";
import { UnruledNotice, useUnruled } from "./_components/unruled-notice";

const SEES_KEY = {
  code: "admin.access.seesCode",
  metadata: "admin.access.seesStructure",
  none: "admin.access.seesNone",
} as const;

export default function AccessPage() {
  const t = useT();
  const { v2 } = useUiVersion();
  // `undefined` while the membership loads: no flash of a refusal, no request.
  // When it cannot be read, an error with a retry, not a skeleton for ever.
  const role = useWorkspaceManageState();
  if (role.canManage === true) return <AccessView />;
  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={t("admin.access.heading")}
        description={t("admin.access.subtitle")}
        tabs={!v2 ? <SectionTabs set="team" /> : undefined}
      />
      {role.failed ? (
        <ErrorState error={role.error} onRetry={role.retry} retrying={role.retrying} />
      ) : role.canManage === undefined ? (
        <Skeleton className="h-40 w-full" />
      ) : (
        // The page says whom to ask in its own words, in place of the generic line.
        <LockedState
          title={t("admin.access.forbiddenTitle")}
          reason={t("admin.access.forbiddenDesc")}
        />
      )}
    </PageShell>
  );
}

function AccessView() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { v2 } = useUiVersion();
  const { confirm, dialog } = useConfirm();
  const [dialogState, setDialogState] = useState<{ form: RuleForm; editing: boolean } | null>(null);
  const [onlyUnruled, setOnlyUnruled] = useState(false);

  const rules = useQuery({
    queryKey: ["access", "rules"],
    queryFn: () => accessApi.listRules(token!),
    enabled: !!token,
  });
  const teams = useQuery({
    queryKey: ["teams"],
    queryFn: () => teamsApi.list(token!),
    enabled: !!token,
  });
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  const unruled = useUnruled();

  const del = useMutation({
    mutationFn: (id: string) => accessApi.deleteRule(token!, id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["access", "rules"] });
      qc.invalidateQueries({ queryKey: ["access", "unruled"] });
      toast.success(t("admin.access.ruleDeleted"));
    },
    onError: (e) => toast.error(t("admin.access.error", { message: (e as Error).message })),
  });

  const allRules = useMemo(() => sortRules(rules.data ?? []), [rules.data]);
  const repoOptions = (repos.data ?? []).map((r) => ({
    value: r.slug,
    label: r.full_name || r.slug,
  }));
  const unruledList = useMemo(
    () => unruledRows(unruled.data?.repos ?? [], repos.data ?? []),
    [unruled.data, repos.data],
  );
  const rows: CodeAccessRow[] = onlyUnruled
    ? unruledList
    : allRules.map((rule) => ({ kind: "rule", id: rule.id, rule }));

  const openNew = (repoSlug = "") => setDialogState({ form: { ...EMPTY_RULE, repoSlug }, editing: false });

  const columns: DataTableColumn<CodeAccessRow>[] = [
    {
      id: "repo", header: t("admin.access.colRepo"), priority: 1, mono: true,
      cell: (r) => (r.kind === "rule" ? repoLabel(r.rule.repo_slug, repos.data ?? []) : r.label),
    },
    {
      id: "team", header: t("admin.access.colTeam"), priority: 2,
      cell: (r) => r.kind === "rule"
        ? (r.rule.team_name ?? r.rule.team_id)
        : <span className="text-[var(--color-subtle-foreground)]">—</span>,
    },
    {
      id: "sees", header: t("admin.access.colSees"), priority: 3,
      cell: (r) => r.kind === "rule"
        ? <StatusPill status={seesStatus(r.rule.visibility)} label={t(SEES_KEY[r.rule.visibility])} />
        : <span className="text-[var(--color-muted-foreground)]">{t("admin.access.adminsOnly")}</span>,
    },
    {
      id: "hidden", header: t("admin.access.colHidden"), priority: 4, numeric: true,
      cell: (r) => (r.kind === "rule" ? r.rule.deny_globs.length : "—"),
    },
  ];

  const menu = (r: CodeAccessRow): RowMenuItem[] => {
    if (r.kind === "unruled") {
      return [{
        id: "add", label: t("admin.access.addRule"), icon: <PlusCircleIcon aria-hidden />,
        onSelect: () => openNew(r.slug),
      }];
    }
    return [
      {
        id: "edit", label: t("admin.access.edit"), icon: <PencilIcon aria-hidden />,
        onSelect: () => setDialogState({ form: formOf(r.rule), editing: true }),
      },
      {
        id: "delete", label: t("common.delete"), icon: <Trash2Icon aria-hidden />,
        destructive: true, separatorBefore: true,
        onSelect: async () => {
          const ok = await confirm({
            title: t("admin.access.confirmDelete"),
            subject: `${repoLabel(r.rule.repo_slug, repos.data ?? [])} · ${r.rule.team_name ?? r.rule.team_id}`,
            confirmLabel: t("common.delete"),
            danger: true,
          });
          if (ok) del.mutate(r.rule.id);
        },
      },
    ];
  };

  const noRules = rules.isSuccess && allRules.length === 0;
  const newRuleButton = (
    <Button onClick={() => openNew()}>
      <PlusIcon aria-hidden />{t("admin.access.newRule")}
    </Button>
  );

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={t("admin.access.heading")}
        description={t("admin.access.subtitle")}
        primary={rules.isSuccess && !noRules ? newRuleButton : undefined}
        tabs={!v2 ? <SectionTabs set="team" /> : undefined}
      />
      <p className="max-w-3xl text-sm text-[var(--color-muted-foreground)]">
        {t("admin.access.sameEverywhere")}
      </p>

      {!noRules && unruled.data && unruled.data.count > 0 && (
        <UnruledNotice
          count={unruled.data.count}
          showing={onlyUnruled}
          onShow={() => setOnlyUnruled((v) => !v)}
        />
      )}

      <DataTable
        label={t("admin.access.tableLabel")}
        columns={columns}
        rows={rows}
        rowId={(r) => r.id}
        rowLabel={(r) => (r.kind === "rule"
          ? `${repoLabel(r.rule.repo_slug, repos.data ?? [])} · ${r.rule.team_name ?? r.rule.team_id}`
          : r.label)}
        onOpen={(r) => {
          if (r.kind === "rule") setDialogState({ form: formOf(r.rule), editing: true });
          else openNew(r.slug);
        }}
        rowMenu={menu}
        loading={rules.isLoading}
        error={rules.isError ? <ErrorState error={rules.error} onRetry={() => rules.refetch()} /> : undefined}
        filtered={onlyUnruled}
        empty={(
          <EmptyState
            variant="first-use"
            title={t("admin.access.emptyTitle")}
            description={t("admin.access.emptyDescription")}
            action={newRuleButton}
          />
        )}
        filteredEmpty={(
          <EmptyState
            variant="compact"
            title={t("admin.access.allHaveRules")}
            onClearFilters={() => setOnlyUnruled(false)}
          />
        )}
      />

      <LimitsPanel />

      {dialogState && (
        <RuleDialog
          key={`${dialogState.editing}:${dialogState.form.repoSlug}:${dialogState.form.teamId}`}
          open
          onOpenChange={(o) => { if (!o) setDialogState(null); }}
          initial={dialogState.form}
          editing={dialogState.editing}
          repoOptions={repoOptions}
          reposState={repos.isError ? "error" : repos.isLoading ? "loading" : "ready"}
          onRetryRepos={() => repos.refetch()}
          teams={teams.data ?? []}
          rules={rules.data ?? []}
        />
      )}
      {dialog}
    </PageShell>
  );
}
