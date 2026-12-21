"use client";

/**
 * /admin/compliance — blocking checks: first-class compliance rules that
 * hard-block APPROVE. One row per check. Blocking + severity=error means any
 * failing check on a matching PR forces a REQUEST_CHANGES verdict regardless
 * of other findings.
 *
 * One of the four routes that read as the "Rules" destination: same header,
 * kind strip and state filter as /admin/review-rules (see
 * `../review-rules/_components/rules-frame.tsx`).
 */

import { Suspense, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  PencilIcon, PlusIcon, PowerIcon, PowerOffIcon, ShieldAlertIcon, Trash2Icon,
} from "lucide-react";

import {
  complianceApi, type ComplianceCheck, type ComplianceCheckIn,
} from "@/lib/api";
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
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Field, TextareaField, TextField } from "@/components/ui/field";
import { FormDialog } from "@/components/ui/form-dialog";
import { KeyValueList } from "@/components/ui/key-value";
import { Select } from "@/components/ui/select";
import { SidePanel } from "@/components/ui/side-panel";
import { SkeletonRows } from "@/components/ui/skeleton";
import { SeverityBadge } from "@/components/ui/status";
import { Switch } from "@/components/ui/switch";
import {
  PanelTitle, RulesHeader, RulesKindNav, StatePill, StateToolbar, useAdminScope, useWideTable,
} from "../review-rules/_components/rules-frame";
import {
  columnsForWidth, failureText, matchesQuery, paginate, SWITCH_STATES, toStateFilter, type StateFilter,
} from "../review-rules/_components/rules-logic";
import { useSearchSync } from "../review-rules/_components/use-search-sync";

const EMPTY: ComplianceCheckIn = {
  name: "",
  description: "",
  scope: "workspace",
  glob_pattern: "**",
  rule: "",
  severity: "error",
  blocking: true,
  enabled: true,
};

const SCHEMA = {
  status: { default: "active" },
  q: {},
  open: {},
} as const;

/** The fields a check is saved with, from a stored one. */
function toInput(row: ComplianceCheck): ComplianceCheckIn {
  const { id: _id, created_by: _by, ...rest } = row;
  void _id;
  void _by;
  return rest;
}

export default function CompliancePage() {
  // useUrlFilters reads the query string: Next wants a Suspense boundary.
  return (
    <Suspense fallback={<PageShell width="wide"><SkeletonRows rows={4} /></PageShell>}>
      <ComplianceView />
    </Suspense>
  );
}

function ComplianceView() {
  const token = useToken();
  const qc = useQueryClient();
  const t = useT();
  const { confirm, dialog } = useConfirm();
  const canSeeMemories = useCanEditPrompts();
  // Checks are written with `require_admin`: nobody else is shown a control
  // whose every use is a 403.
  const canWrite = useAdminScope();
  const wide = useWideTable();
  const failed = (e: unknown) =>
    t("admin.compliance.saveFailed", { message: failureText(e, t("admin.compliance.adminOnly")) });

  const { values, set } = useUrlFilters(SCHEMA);
  const filter: StateFilter = toStateFilter(values.status as string, SWITCH_STATES);
  const urlQuery = values.q as string;
  const openId = (values.open as string) || null;
  const [search, setSearch] = useSearchSync(urlQuery, (q) => set({ q: q || undefined }));
  const [page, setPage] = useState(0);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<ComplianceCheck | null>(null);

  const chooseFilter = (f: StateFilter) => {
    setPage(0);
    set({ status: f });
  };

  const list = useQuery({
    queryKey: ["compliance"],
    queryFn: () => complianceApi.list(token!),
    enabled: !!token,
  });

  const rows = useMemo(() => list.data ?? [], [list.data]);
  const counts = useMemo(() => {
    const enabled = rows.filter((r) => r.enabled).length;
    return { active: enabled, disabled: rows.length - enabled, all: rows.length };
  }, [rows]);

  const visible = useMemo(
    () => rows
      .filter((r) => filter === "all" || (filter === "active" ? r.enabled : !r.enabled))
      .filter((r) => matchesQuery(`${r.name} ${r.description} ${r.scope} ${r.glob_pattern} ${r.rule}`, urlQuery)),
    [rows, filter, urlQuery],
  );
  const shown = paginate(visible, page);

  const refresh = () => qc.invalidateQueries({ queryKey: ["compliance"] });

  const toggle = useMutation({
    mutationFn: (row: ComplianceCheck) =>
      complianceApi.update(token!, row.id, { ...toInput(row), enabled: !row.enabled }),
    onSuccess: () => { refresh(); toast.success(t("admin.compliance.saved")); },
    onError: (e) => toast.error(failed(e)),
  });

  const remove = useMutation({
    mutationFn: (row: ComplianceCheck) => complianceApi.remove(token!, row.id),
    onSuccess: (_r, row) => {
      refresh();
      if (openId === row.id) set({ open: undefined });
      toast.success(t("admin.compliance.removed"));
    },
    onError: (e) => toast.error(failed(e)),
  });

  const askRemove = async (row: ComplianceCheck) => {
    const ok = await confirm({
      title: t("admin.compliance.confirmDelete", { name: row.name }),
      confirmLabel: t("common.delete"),
      danger: true,
    });
    if (ok) remove.mutate(row);
  };

  const firstUse = !!list.data && rows.length === 0;
  const addButton = (
    <Button onClick={() => setCreating(true)}>
      <PlusIcon /> {t("admin.compliance.newCheck")}
    </Button>
  );

  const columns: DataTableColumn<ComplianceCheck>[] = columnsForWidth<DataTableColumn<ComplianceCheck>>([
    {
      id: "name", header: t("admin.compliance.labelName"), priority: 1, className: "w-full min-w-[8rem] max-w-0 xl:w-auto xl:min-w-[14rem] xl:max-w-none",
      cell: (r) => (
        <span className="block truncate font-medium xl:max-w-[30rem]" title={r.name}>{r.name}</span>
      ),
    },
    {
      id: "applies", header: t("admin.compliance.colApplies"), priority: 4, mono: true,
      cell: (r) => (
        <span className="flex flex-wrap items-center gap-1.5">
          <span className="font-sans text-[var(--color-muted-foreground)]">{r.scope}</span>
          <Tag className="font-mono">{r.glob_pattern}</Tag>
        </span>
      ),
    },
    {
      id: "severity", header: t("admin.compliance.labelSeverity"), priority: 5, cards: "hide",
      cell: (r) => (
        <SeverityBadge
          severity={r.severity === "error" ? "error" : "warning"}
          label={t(r.severity === "error" ? "admin.compliance.severityError" : "admin.compliance.severityWarn")}
        />
      ),
    },
    {
      id: "blocking", header: t("admin.compliance.colEffect"), priority: 6, cards: "hide",
      cell: (r) => (
        <Tag>
          {r.blocking && <ShieldAlertIcon aria-hidden />}
          {r.blocking ? t("admin.compliance.effectBlocking") : t("admin.compliance.advisory")}
        </Tag>
      ),
    },
    {
      id: "state", header: t("admin.reviewRules.colState"), priority: 2,
      cell: (r) => (
        <StatePill
          state={r.enabled ? "active" : "disabled"}
          label={r.enabled ? t("admin.compliance.stateOn") : t("admin.compliance.stateOff")}
        />
      ),
    },
  ], wide, ["severity", "blocking"]);

  const rowMenu = (r: ComplianceCheck): RowMenuItem[] => [
    { id: "edit", label: t("common.edit"), icon: <PencilIcon />, onSelect: () => setEditing(r) },
    {
      id: "toggle",
      label: r.enabled ? t("admin.compliance.turnOff") : t("admin.compliance.turnOn"),
      icon: r.enabled ? <PowerOffIcon /> : <PowerIcon />,
      onSelect: () => toggle.mutate(r),
    },
    {
      id: "delete", label: t("common.delete"), icon: <Trash2Icon />, destructive: true, separatorBefore: true,
      onSelect: () => { void askRemove(r); },
    },
  ];

  const openRow = openId ? visible.find((r) => r.id === openId) ?? rows.find((r) => r.id === openId) : undefined;
  const openIndex = openRow ? visible.indexOf(openRow) : -1;
  const goTo = (i: number) => {
    const r = visible[i];
    if (r) set({ open: r.id });
  };

  return (
    <PageShell width="wide">
      <RulesHeader current="checks" primary={canWrite && !firstUse ? addButton : undefined} />

      <RulesKindNav current="checks" repo={null} showMemories={canSeeMemories !== false} />

      {list.data && !canWrite && (
        <Callout tone="info">{t("admin.compliance.adminOnly")}</Callout>
      )}

      <DataTable
        label={t("admin.compliance.title")}
        columns={columns}
        rows={shown.rows}
        rowId={(r) => r.id}
        rowLabel={(r) => r.name}
        onOpen={(r) => set({ open: r.id })}
        openId={openRow?.id ?? null}
        rowMenu={canWrite ? rowMenu : undefined}
        toolbar={
          <StateToolbar
            states={SWITCH_STATES}
            value={filter}
            onValueChange={chooseFilter}
            counts={counts}
            label={t("admin.reviewRules.stateLabel")}
            stateLabel={(s) => t(`admin.compliance.filter.${s}`)}
            search={search}
            onSearch={(v) => { setPage(0); setSearch(v); }}
            searchLabel={t("admin.compliance.searchPlaceholder")}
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
            icon={ShieldAlertIcon}
            title={t("admin.compliance.emptyTitle")}
            description={t(canWrite ? "admin.compliance.emptyDesc" : "admin.compliance.emptyDescReadOnly")}
            action={canWrite ? addButton : undefined}
          />
        }
        filteredEmpty={
          <EmptyState
            variant="compact"
            title={t("admin.compliance.noMatch")}
            onClearFilters={() => { setPage(0); set({ status: "all", q: undefined }); }}
          />
        }
        cardMeta={(r) => [
          <span key="a" className="font-sans">{r.scope}</span>,
          <span key="g">{r.glob_pattern}</span>,
        ]}
      />

      {openId && (
        <CheckPanel
          row={openRow}
          loading={list.isLoading}
          onClose={() => set({ open: undefined })}
          onPrevious={openIndex > 0 ? () => goTo(openIndex - 1) : undefined}
          onNext={openIndex >= 0 && openIndex < visible.length - 1 ? () => goTo(openIndex + 1) : undefined}
          onEdit={canWrite ? () => openRow && setEditing(openRow) : undefined}
        />
      )}

      {creating && (
        <CheckFormDialog
          initial={EMPTY}
          onClose={() => setCreating(false)}
          failed={failed}
          onSave={async (payload) => {
            await complianceApi.create(token!, payload);
            refresh();
            toast.success(t("admin.compliance.created"));
          }}
        />
      )}
      {editing && (
        <CheckFormDialog
          key={editing.id}
          check={editing}
          initial={toInput(editing)}
          onClose={() => setEditing(null)}
          failed={failed}
          onSave={async (payload) => {
            await complianceApi.update(token!, editing.id, payload);
            refresh();
            toast.success(t("admin.compliance.saved"));
          }}
        />
      )}
      {dialog}
    </PageShell>
  );
}

/** One check, read: what it applies to, what it does, the rule's own words. */
function CheckPanel({
  row, loading, onClose, onPrevious, onNext, onEdit,
}: {
  row: ComplianceCheck | undefined;
  loading: boolean;
  onClose: () => void;
  onPrevious?: () => void;
  onNext?: () => void;
  /** Absent for somebody who may not change checks: no Edit is drawn. */
  onEdit?: () => void;
}) {
  const t = useT();
  if (!row) {
    return (
      <SidePanel
        open
        onClose={onClose}
        title={t("admin.compliance.title")}
        state={loading ? "loading" : "notFound"}
      />
    );
  }
  return (
    <SidePanel
      open
      onClose={onClose}
      title={<PanelTitle text={row.name} />}
      status={(
        <StatePill
          state={row.enabled ? "active" : "disabled"}
          label={row.enabled ? t("admin.compliance.stateOn") : t("admin.compliance.stateOff")}
        />
      )}
      onPrevious={onPrevious}
      onNext={onNext}
      footer={onEdit ? (
        <div className="flex justify-end">
          <Button variant="outline" onClick={onEdit}>
            <PencilIcon /> {t("common.edit")}
          </Button>
        </div>
      ) : undefined}
    >
      <div className="space-y-5">
        {row.description && <p className="text-sm">{row.description}</p>}
        <KeyValueList
          items={[
            { key: t("admin.compliance.labelScope"), value: row.scope },
            { key: t("admin.compliance.labelGlob"), value: row.glob_pattern, mono: true },
            {
              key: t("admin.compliance.labelSeverity"),
              value: (
                <SeverityBadge
                  severity={row.severity === "error" ? "error" : "warning"}
                  label={t(row.severity === "error" ? "admin.compliance.severityError" : "admin.compliance.severityWarn")}
                />
              ),
            },
            {
              key: t("admin.compliance.colEffect"),
              value: row.blocking ? t("admin.compliance.effectBlocking") : t("admin.compliance.advisory"),
            },
            ...(row.created_by ? [{ key: t("admin.reviewRules.addedBy"), value: row.created_by }] : []),
          ]}
        />
        <section className="space-y-1">
          <h3 className="text-xs font-medium text-[var(--color-muted-foreground)]">{t("admin.compliance.labelRule")}</h3>
          <p className="whitespace-pre-wrap text-sm">{row.rule}</p>
        </section>
      </div>
    </SidePanel>
  );
}

/** Adding or editing one check. Mounted only while open. */
function CheckFormDialog({
  check, initial, onSave, onClose, failed,
}: {
  check?: ComplianceCheck;
  initial: ComplianceCheckIn;
  onSave: (p: ComplianceCheckIn) => Promise<void>;
  onClose: () => void;
  /** The sentence for a failed save; a 403 is said in words. */
  failed: (e: unknown) => string;
}) {
  const t = useT();
  const [name, setName] = useState(initial.name);
  const [description, setDescription] = useState(initial.description);
  const [scope, setScope] = useState(initial.scope);
  const [glob, setGlob] = useState(initial.glob_pattern);
  const [rule, setRule] = useState(initial.rule);
  const [severity, setSeverity] = useState<"error" | "warn">(initial.severity);
  const [blocking, setBlocking] = useState(initial.blocking);
  const [enabled, setEnabled] = useState(initial.enabled);

  const save = useMutation({
    mutationFn: () => onSave({
      name, description, scope, glob_pattern: glob, rule, severity, blocking, enabled,
    }),
    onSuccess: onClose,
  });

  return (
    <FormDialog
      open
      onOpenChange={(o) => { if (!o) onClose(); }}
      size="md"
      title={check ? t("admin.compliance.editCheck") : t("admin.compliance.newCheck")}
      description={t("admin.reviewRules.hint.checks")}
      submitLabel={check ? t("admin.compliance.save") : t("admin.compliance.newCheck")}
      submitting={save.isPending}
      submitDisabled={!name.trim() || !rule.trim()}
      onSubmit={() => save.mutate()}
      error={save.error ? failed(save.error) : undefined}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField
          label={t("admin.compliance.labelName")}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Field label={t("admin.compliance.labelSeverity")}>
          {(p) => (
            <Select
              id={p.id}
              className="w-full"
              value={severity}
              onChange={(v) => setSeverity(v as "error" | "warn")}
              options={[
                { value: "error", label: t("admin.compliance.severityError") },
                { value: "warn", label: t("admin.compliance.severityWarn") },
              ]}
            />
          )}
        </Field>
        <TextField
          label={t("admin.compliance.labelScope")}
          value={scope}
          onChange={(e) => setScope(e.target.value)}
          placeholder={t("admin.compliance.placeholderScope")}
        />
        <TextField
          label={t("admin.compliance.labelGlob")}
          value={glob}
          onChange={(e) => setGlob(e.target.value)}
          placeholder={t("admin.compliance.placeholderGlob")}
        />
      </div>
      <TextareaField
        label={t("admin.compliance.labelRule")}
        rows={3}
        value={rule}
        onChange={(e) => setRule(e.target.value)}
        placeholder={t("admin.compliance.placeholderRule")}
      />
      <TextField
        label={t("admin.compliance.labelDescription")}
        value={description}
        onChange={(e) => setDescription(e.target.value)}
        optional
      />
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
        <label className="flex items-center gap-2">
          <Switch checked={blocking} onCheckedChange={setBlocking} />
          {t("admin.compliance.blockingToggle")}
        </label>
        <label className="flex items-center gap-2">
          <Switch checked={enabled} onCheckedChange={setEnabled} />
          {t("admin.compliance.enabledToggle")}
        </label>
      </div>
    </FormDialog>
  );
}
