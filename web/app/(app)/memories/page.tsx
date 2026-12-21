"use client";

/**
 * /memories — what the team has taught the reviewers.
 *
 * A memory is one short fact every review is told ("we never log card
 * numbers", "this service must stay idempotent"): for the whole workspace,
 * for one repository, or for the files under one directory of it. People add
 * them here or with a command in a pull request. A memory a trusted person
 * asked for is active at once; one from anybody else, or one that changes an
 * existing memory's meaning, waits here PENDING until an editor approves it —
 * only active memories reach a prompt.
 *
 * One of the four routes that read as the "Rules" destination: same header,
 * kind strip and state filter as /admin/review-rules (see
 * `admin/review-rules/_components/rules-frame.tsx`).
 *
 * `?repo=<slug>` opens a repository's memories directly (the review settings
 * link here from their Learning section). `?view=learning`, the old second
 * view of this page, now leads to Review settings › Learning, where that
 * section lives.
 */

import { Suspense, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  BrainIcon, CheckIcon, ExternalLinkIcon, PencilIcon, PlusIcon, Trash2Icon, XIcon,
} from "lucide-react";

import {
  api,
  memoriesApi,
  type Memory,
  type MemoryStatus,
  type RepoOut,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useLatest } from "@/lib/use-latest";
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
import { TextareaField, TextField } from "@/components/ui/field";
import { FormDialog } from "@/components/ui/form-dialog";
import { KeyValueList } from "@/components/ui/key-value";
import { LockedState } from "@/components/ui/locked-state";
import { Meter } from "@/components/ui/progress";
import { SidePanel } from "@/components/ui/side-panel";
import { SkeletonRows } from "@/components/ui/skeleton";
import { OriginTag as OriginPill } from "@/components/ui/status";
import {
  RulesHeader, RulesKindNav, ScopeSelect, StatePill, StateToolbar, useWideTable,
} from "../admin/review-rules/_components/rules-frame";
import {
  columnsForWidth, matchesQuery, openAfterDecision, paginate, PROPOSAL_STATES, toProposalFilter,
  type StateFilter,
} from "../admin/review-rules/_components/rules-logic";
import { useSearchSync } from "../admin/review-rules/_components/use-search-sync";

/** Server limit (src/review/memories.py), repeated so a value is refused at
 *  the keyboard rather than by a 422. */
const MAX_TEXT = 800;

const SCHEMA = {
  repo: {},
  status: { default: "active" },
  q: {},
  open: {},
  view: {},
} as const;

function OriginTag({ origin }: { origin: Memory["origin"] }) {
  const t = useT();
  if (origin === "manual") return <Tag>{t("memories.origin.manual")}</Tag>;
  return <OriginPill origin={origin} label={t(`memories.origin.${origin}`)} />;
}

export default function MemoriesPage() {
  // useUrlFilters reads the query string: Next wants a Suspense boundary.
  return (
    <Suspense fallback={<PageShell width="wide"><SkeletonRows rows={4} /></PageShell>}>
      <MemoriesView />
    </Suspense>
  );
}

function MemoriesView() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const router = useRouter();
  const { confirm, dialog } = useConfirm();

  // Owner / admin / editor only (`require_memories_access`): a viewer or member
  // is told so instead of being shown a page whose every request is a 403.
  const allowed = useCanEditPrompts();
  const wide = useWideTable();

  const { values, set } = useUrlFilters(SCHEMA);
  const repo = (values.repo as string) || null;
  const filter = toProposalFilter(values.status as string);
  const urlQuery = values.q as string;
  const openId = (values.open as string) || null;
  const [search, setSearch] = useSearchSync(urlQuery, (q) => set({ q: q || undefined }));
  const [page, setPage] = useState(0);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Memory | null>(null);

  // The old "Learning" view of this page lives in Review settings now.
  const learningHref = repo
    ? `/review-settings?repo=${encodeURIComponent(repo)}&section=learning`
    : "/review-settings?section=learning";
  const wantsLearning = values.view === "learning";
  useEffect(() => {
    if (wantsLearning) router.replace(learningHref);
  }, [wantsLearning, learningHref, router]);

  const chooseRepo = (slug: string | null) => {
    setPage(0);
    set({ repo: slug ?? undefined, open: undefined });
  };
  const chooseFilter = (f: StateFilter) => {
    setPage(0);
    set({ status: f });
  };

  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token && allowed === true,
  });
  const repoSlugs = useMemo(
    () => (repos.data ?? []).map((r) => r.slug).sort((a, b) => a.localeCompare(b)),
    [repos.data],
  );

  const list = useQuery({
    queryKey: ["memories", repo ?? "", filter],
    queryFn: () => memoriesApi.list(token!, {
      scope: repo ? "all" : "workspace",
      repo,
      status: filter === "all" ? null : filter,
    }),
    enabled: !!token && allowed === true,
  });
  const preview = useQuery({
    queryKey: ["memories-preview", repo ?? ""],
    queryFn: () => memoriesApi.preview(token!, repo),
    enabled: !!token && allowed === true,
  });
  const canEdit = !!list.data?.can_edit;

  const visible = useMemo(() => {
    const rows = list.data?.memories ?? [];
    return rows.filter((r) => matchesQuery(`${r.text} ${r.path_glob}`, urlQuery));
  }, [list.data, urlQuery]);
  const shown = paginate(visible, page);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["memories"] });
    qc.invalidateQueries({ queryKey: ["memories-preview"] });
  };

  const bulk = useMutation({
    mutationFn: async (v: { action: "active" | "rejected" | "delete"; ids: number[] }) => {
      if (v.action === "delete") return memoriesApi.bulkDelete(token!, v.ids);
      return memoriesApi.bulkStatus(token!, v.ids, v.action);
    },
    onSuccess: (_r, v) => {
      refresh();
      toast.success(t(`memories.bulkDone.${v.action}`));
    },
    onError: (e) => toast.error(t("memories.saveFailed", { message: (e as Error).message })),
  });

  const one = useMutation({
    mutationFn: (v: { id: number; status: MemoryStatus }) =>
      memoriesApi.update(token!, v.id, { status: v.status }),
    onSuccess: () => refresh(),
    onError: (e) => toast.error(t("memories.saveFailed", { message: (e as Error).message })),
  });

  // Approving or rejecting the open memory while the list shows only Pending
  // takes it out of the list: the panel moves on to the next one instead of
  // saying the memory no longer exists. The move is judged when the request
  // comes back, on the page as it is then: the person may have closed the
  // panel, opened another memory or typed a search in the meantime, and the
  // `set` of the click's render would put the old URL back.
  const latest = useLatest({ openId, filter, set, ids: visible.map((r) => String(r.id)) });
  const decide = (id: number, status: MemoryStatus) => {
    const idsAtClick = latest.current.ids;
    one.mutate({ id, status }, {
      onSuccess: () => {
        const now = latest.current;
        const move = openAfterDecision(now, String(id), status, idsAtClick);
        if (move) now.set(move);
      },
    });
  };

  const removeMany = async (ids: number[], onDone?: () => void) => {
    const ok = await confirm({
      title: t("memories.confirmDelete", { count: ids.length }),
      confirmLabel: t("common.delete"),
      danger: true,
    });
    if (ok) bulk.mutate({ action: "delete", ids }, { onSuccess: onDone });
  };
  const removeOne = async (memory: Memory) => {
    const ok = await confirm({
      title: t("memories.confirmDeleteOne"),
      description: memory.text.length > 120 ? `${memory.text.slice(0, 120)}…` : memory.text,
      confirmLabel: t("common.delete"),
      danger: true,
    });
    if (!ok) return;
    bulk.mutate({ action: "delete", ids: [memory.id] }, {
      onSuccess: () => {
        const now = latest.current;
        if (now.openId === String(memory.id)) now.set({ open: undefined });
      },
    });
  };

  const counts = list.data?.counts;
  const budget = preview.data;
  const firstUse = !!list.data && counts?.all === 0;
  const stateLabel = (s: StateFilter) => t(`memories.filter.${s}`);
  const scopeText = (m: Memory) => t(`memories.scope.${m.scope}`);

  const addButton = (
    <Button onClick={() => setCreating(true)} data-tour="memories-add">
      <PlusIcon /> {t("memories.add")}
    </Button>
  );

  const columns: DataTableColumn<Memory>[] = columnsForWidth<DataTableColumn<Memory>>([
    {
      id: "text", header: t("memories.colMemory"), priority: 1, className: "w-full min-w-[8rem] max-w-0 xl:w-auto xl:min-w-[18rem] xl:max-w-none",
      cell: (m) => (
        <span className="block truncate font-medium xl:max-w-[40rem]" title={m.text}>{m.text}</span>
      ),
    },
    {
      id: "applies", header: t("memories.colApplies"), priority: 4, mono: true,
      cell: (m) => (
        <span className="flex flex-wrap items-center gap-1.5">
          <span className="font-sans text-[var(--color-muted-foreground)]">
            {m.repo_slug ?? scopeText(m)}
          </span>
          {m.path_glob && <Tag className="font-mono">{m.path_glob}</Tag>}
        </span>
      ),
    },
    {
      id: "source", header: t("memories.colSource"), priority: 5, cards: "hide",
      cell: (m) => <OriginTag origin={m.origin} />,
    },
    {
      id: "state", header: t("memories.colState"), priority: 2,
      cell: (m) => <StatePill state={m.status} label={t(`memories.status.${m.status}`)} />,
    },
  ], wide, ["source"]);

  const rowMenu = (m: Memory): RowMenuItem[] => {
    const items: RowMenuItem[] = [];
    if (m.status !== "active") {
      items.push({
        id: "approve", label: t("memories.approve"), icon: <CheckIcon />,
        onSelect: () => decide(m.id, "active"),
      });
    }
    if (m.status === "pending") {
      items.push({
        id: "reject", label: t("memories.reject"), icon: <XIcon />,
        onSelect: () => decide(m.id, "rejected"),
      });
    }
    items.push({ id: "edit", label: t("memories.edit"), icon: <PencilIcon />, onSelect: () => setEditing(m) });
    items.push({
      id: "delete", label: t("common.delete"), icon: <Trash2Icon />, destructive: true, separatorBefore: true,
      onSelect: () => { void removeOne(m); },
    });
    return items;
  };

  const openRow = openId ? visible.find((r) => String(r.id) === openId) : undefined;
  const openIndex = openRow ? visible.indexOf(openRow) : -1;
  const goTo = (i: number) => {
    const r = visible[i];
    if (r) set({ open: String(r.id) });
  };

  const header = (
    <RulesHeader
      current="memories"
      tour="page-memories"
      primary={allowed === true && canEdit && !firstUse ? addButton : undefined}
      overflow={allowed === true ? [{ key: "learning", label: t("memories.learningLink"), href: learningHref }] : []}
    />
  );

  if (allowed !== true) {
    return (
      <PageShell width="wide">
        {header}
        {allowed === false ? (
          <LockedState
            title={t("memories.forbiddenTitle")}
            description={t("memories.forbiddenDesc")}
            role={t("memories.lockedRole")}
          />
        ) : (
          <SkeletonRows rows={4} />
        )}
      </PageShell>
    );
  }

  return (
    <PageShell width="wide">
      {header}

      <RulesKindNav
        current="memories"
        repo={repo}
        showMemories
        pending={{ count: counts?.pending ?? 0, onShow: filter === "pending" ? undefined : () => chooseFilter("pending") }}
        scope={<ScopeSelect repo={repo} repoSlugs={repoSlugs} onChange={chooseRepo} />}
      />

      {list.data && !canEdit && (
        <Callout tone="info">{t("memories.readOnly")}</Callout>
      )}

      {filter === "pending" && (counts?.pending ?? 0) > 0 && (
        <Callout tone="info">{t("memories.whyPending")}</Callout>
      )}

      <DataTable
        label={t("memories.title")}
        columns={columns}
        rows={shown.rows}
        rowId={(m) => String(m.id)}
        rowLabel={(m) => m.text}
        onOpen={(m) => set({ open: String(m.id) })}
        openId={openRow ? String(openRow.id) : null}
        rowMenu={canEdit ? rowMenu : undefined}
        selectable={canEdit}
        bulkActions={({ ids, clear }) => {
          const numbers = ids.map(Number);
          return (
            <>
              <Button size="sm" variant="secondary" disabled={bulk.isPending}
                      onClick={() => bulk.mutate({ action: "active", ids: numbers }, { onSuccess: clear })}>
                <CheckIcon /> {t("memories.approve")}
              </Button>
              <Button size="sm" variant="outline" disabled={bulk.isPending}
                      onClick={() => bulk.mutate({ action: "rejected", ids: numbers }, { onSuccess: clear })}>
                <XIcon /> {t("memories.reject")}
              </Button>
              <Button size="sm" variant="ghost" disabled={bulk.isPending}
                      onClick={() => { void removeMany(numbers, clear); }}
                      className="text-[var(--color-destructive)] hover:bg-[var(--color-destructive-soft)] hover:text-[var(--color-destructive)]">
                <Trash2Icon /> {t("common.delete")}
              </Button>
            </>
          );
        }}
        toolbar={
          <StateToolbar
            states={PROPOSAL_STATES}
            value={filter}
            onValueChange={chooseFilter}
            counts={counts ? {
              pending: counts.pending > 0 ? counts.pending : undefined,
              all: counts.all,
            } : undefined}
            label={t("memories.stateLabel")}
            stateLabel={stateLabel}
            search={search}
            onSearch={(v) => { setPage(0); setSearch(v); }}
            searchLabel={t("memories.searchPlaceholder")}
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
            icon={BrainIcon}
            title={t("memories.emptyTitle")}
            description={t("memories.emptyDesc")}
            action={canEdit ? addButton : undefined}
          />
        }
        filteredEmpty={
          <EmptyState
            variant="compact"
            title={t("memories.noMatch")}
            onClearFilters={() => { setPage(0); set({ status: "all", q: undefined }); }}
          />
        }
        cardMeta={(m) => [
          <OriginTag key="o" origin={m.origin} />,
          <span key="a" className="font-sans">{m.repo_slug ?? scopeText(m)}</span>,
          m.path_glob ? <span key="g">{m.path_glob}</span> : null,
        ]}
      />

      {budget && (
        <div className="space-y-2">
          <Meter
            label={t("memories.budgetTitle")}
            value={budget.chars}
            limit={budget.budget}
            unit={t("memories.unitChars")}
          />
          {/* The room counts what a review is told, which for a repository
              includes the workspace memories its list does not show. */}
          <p className="text-xs text-[var(--color-muted-foreground)]">
            {repo ? t("memories.budgetHintRepo", { repo }) : t("memories.budgetHintWorkspace")}
          </p>
          {!budget.enabled && <Callout tone="warning">{t("memories.disabled")}</Callout>}
          {budget.omitted > 0 && (
            <Callout tone="warning">{t("memories.budgetOmitted", { count: budget.omitted })}</Callout>
          )}
        </div>
      )}

      {openId && (
        <MemoryPanel
          memory={openRow}
          loading={list.isLoading}
          canEdit={canEdit}
          onClose={() => set({ open: undefined })}
          onPrevious={openIndex > 0 ? () => goTo(openIndex - 1) : undefined}
          onNext={openIndex >= 0 && openIndex < visible.length - 1 ? () => goTo(openIndex + 1) : undefined}
          onStatus={(status) => openRow && decide(openRow.id, status)}
          onEdit={() => openRow && setEditing(openRow)}
          busy={one.isPending}
        />
      )}

      {creating && (
        <MemoryFormDialog
          hasRepo={!!repo}
          repo={repo}
          onClose={() => setCreating(false)}
          onSave={async ({ text, path_glob }) => {
            await memoriesApi.create(token!, {
              text, path_glob: path_glob || null, repo_slug: repo, status: "active",
            });
            refresh();
            toast.success(t("memories.created"));
          }}
        />
      )}
      {editing && (
        <MemoryFormDialog
          key={editing.id}
          memory={editing}
          hasRepo={!!editing.repo_slug}
          repo={editing.repo_slug}
          onClose={() => setEditing(null)}
          onSave={async ({ text, path_glob }) => {
            await memoriesApi.update(token!, editing.id, { text, path_glob });
            refresh();
            toast.success(t("memories.saved"));
          }}
        />
      )}
      {dialog}
    </PageShell>
  );
}

/** One memory, read in full, with the decisions a lead takes on it. */
function MemoryPanel({
  memory, loading, canEdit, onClose, onPrevious, onNext, onStatus, onEdit, busy,
}: {
  memory: Memory | undefined;
  loading: boolean;
  canEdit: boolean;
  onClose: () => void;
  onPrevious?: () => void;
  onNext?: () => void;
  onStatus: (s: MemoryStatus) => void;
  onEdit: () => void;
  busy: boolean;
}) {
  const t = useT();
  if (!memory) {
    return (
      <SidePanel
        open
        onClose={onClose}
        title={t("memories.title")}
        state={loading ? "loading" : "notFound"}
      />
    );
  }
  return (
    <SidePanel
      open
      onClose={onClose}
      title={t("memories.panelTitle")}
      status={<StatePill state={memory.status} label={t(`memories.status.${memory.status}`)} />}
      onPrevious={onPrevious}
      onNext={onNext}
      footer={canEdit ? (
        <div className="flex flex-wrap items-center justify-end gap-2">
          {memory.status === "pending" && (
            <Button variant="outline" disabled={busy} onClick={() => onStatus("rejected")}>
              <XIcon /> {t("memories.reject")}
            </Button>
          )}
          {memory.status !== "active" && (
            <Button disabled={busy} onClick={() => onStatus("active")}>
              <CheckIcon /> {t("memories.approve")}
            </Button>
          )}
          <Button variant="outline" onClick={onEdit}>
            <PencilIcon /> {t("memories.edit")}
          </Button>
        </div>
      ) : undefined}
    >
      <div className="space-y-5">
        <p className="whitespace-pre-wrap break-words text-sm">{memory.text}</p>
        <KeyValueList
          items={[
            { key: t("memories.colApplies"), value: memory.repo_slug ?? t(`memories.scope.${memory.scope}`) },
            ...(memory.path_glob ? [{ key: t("memories.labelGlob"), value: memory.path_glob, mono: true }] : []),
            { key: t("memories.colSource"), value: <OriginTag origin={memory.origin} /> },
            ...(memory.created_by ? [{ key: t("memories.addedBy"), value: memory.created_by }] : []),
            ...(memory.source_url
              ? [{
                key: t("memories.source"),
                value: (
                  <a
                    href={memory.source_url}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="inline-flex items-center gap-1 text-[var(--color-primary)] underline-offset-4 hover:underline"
                  >
                    {t("memories.source")} <ExternalLinkIcon aria-hidden className="size-3" />
                  </a>
                ),
              }]
              : []),
          ]}
        />
      </div>
    </SidePanel>
  );
}

/** Adding or editing one memory. Mounted only while open. */
function MemoryFormDialog({
  memory, hasRepo, repo, onSave, onClose,
}: {
  memory?: Memory;
  hasRepo: boolean;
  repo: string | null;
  onSave: (v: { text: string; path_glob: string }) => Promise<void>;
  onClose: () => void;
}) {
  const t = useT();
  const [text, setText] = useState(memory?.text ?? "");
  const [glob, setGlob] = useState(memory?.path_glob ?? "");
  const valid = text.trim().length > 0 && text.length <= MAX_TEXT;

  const save = useMutation({
    mutationFn: () => onSave({ text: text.trim(), path_glob: hasRepo ? glob.trim() : "" }),
    onSuccess: onClose,
  });

  return (
    <FormDialog
      open
      onOpenChange={(o) => { if (!o) onClose(); }}
      size="sm"
      title={memory ? t("memories.editTitle") : t("memories.newTitle")}
      description={repo ? t("memories.newRepo", { repo }) : t("memories.newWorkspace")}
      submitLabel={memory ? t("common.save") : t("memories.add")}
      submitting={save.isPending}
      submitDisabled={!valid}
      onSubmit={() => save.mutate()}
      error={save.error ? t("memories.saveFailed", { message: (save.error as Error).message }) : undefined}
    >
      <TextareaField
        label={t("memories.labelText")}
        rows={4}
        value={text}
        maxLength={MAX_TEXT}
        placeholder={t("memories.placeholderText")}
        onChange={(e) => setText(e.target.value)}
        hint={`${text.length} / ${MAX_TEXT}`}
      />
      {hasRepo && (
        <TextField
          label={t("memories.labelGlob")}
          value={glob}
          placeholder="src/billing"
          onChange={(e) => setGlob(e.target.value)}
          hint={t("memories.globHint")}
          optional
          className="[&_input]:font-mono"
        />
      )}
    </FormDialog>
  );
}

