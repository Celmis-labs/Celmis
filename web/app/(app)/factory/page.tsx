"use client";

/**
 * /factory — the Software Factory's tasks (design §7.1, §7.2a).
 *
 * What is drawn follows the status document and nothing else: no licence is
 * the page that explains the factory, no access is the page that says whom to
 * ask, a lapsed licence or a used-up trial keeps the history readable under a
 * banner, and only a licensed person with access, on a licence with tasks
 * left, is offered "New task". The API is the real gate for every one of
 * them; this decides what to draw.
 *
 * The form that creates a task is enterprise (web/ee/factory).
 */

import { useRef, useState } from "react";
import Link from "next/link";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { FactoryIcon, PlusIcon } from "lucide-react";

import {
  FactoryGate, LicenceBanner, Shell, TrialStrip,
} from "@/app/(app)/factory/_components/states";
import { TaskStatusPill } from "@/app/(app)/factory/_components/parts";
import { EngineChoice } from "@/ee/factory/engine-choice";
import { NewTaskDialog } from "@/ee/factory/new-task-dialog";
import { TrackerSettings } from "@/ee/factory/tracker-settings";
import { WorkspaceSwitch } from "@/ee/factory/workspace-switch";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Select } from "@/components/ui/select";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, type RepoOut } from "@/lib/api";
import {
  TASK_STATUSES, canCreateTask, factoryApi, useRepoNames, type FactoryStatusDoc, type FactoryTask,
} from "@/lib/factory";
import { formatDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

export default function FactoryPage() {
  return <FactoryGate>{(status) => <TaskList status={status} />}</FactoryGate>;
}

const ANY = "";

function TaskList({ status }: { status: FactoryStatusDoc }) {
  const t = useT();
  const repoName = useRepoNames();
  const token = useToken();
  const [taskStatus, setTaskStatus] = useState(ANY);
  const [repo, setRepo] = useState(ANY);
  const [creating, setCreating] = useState(false);
  // The button that opened the dialog gets focus back when it closes.
  const opener = useRef<HTMLButtonElement | null>(null);
  const openNew = (e: React.MouseEvent<HTMLButtonElement>) => {
    opener.current = e.currentTarget;
    setCreating(true);
  };

  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  const tasks = useInfiniteQuery({
    queryKey: ["factory-tasks", taskStatus, repo],
    queryFn: ({ pageParam }) =>
      factoryApi.tasks(token!, { status: taskStatus, repo, cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: !!token,
  });

  const rows: FactoryTask[] = tasks.data?.pages.flatMap((p) => p.tasks) ?? [];
  const filtered = taskStatus !== ANY || repo !== ANY;
  const canCreate = canCreateTask(status);

  return (
    <Shell
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <TrackerSettings status={status} />
          <WorkspaceSwitch status={status} />
          <Link href="/factory/runners" className={buttonVariants({ variant: "outline" })}>
            {t("factory.runner.list.title")}
          </Link>
          {canCreate && (
            <Button onClick={openNew}>
              <PlusIcon aria-hidden className="size-4" />
              {t("factory.new.button")}
            </Button>
          )}
        </div>
      }
    >
      <LicenceBanner status={status} />
      <TrialStrip status={status} />
      <EngineChoice status={status} />

      <div className="flex flex-wrap items-center gap-2">
        <Select
          value={taskStatus}
          onChange={setTaskStatus}
          options={[
            { value: ANY, label: t("factory.filter.anyStatus") },
            ...TASK_STATUSES.map((s) => ({ value: s, label: t(`factory.status.${s}`) })),
          ]}
        />
        <Select
          value={repo}
          onChange={setRepo}
          options={[
            { value: ANY, label: t("factory.filter.anyRepo") },
            ...(repos.data ?? []).map((r) => ({ value: r.slug, label: r.full_name || r.slug })),
          ]}
        />
      </div>

      <Card>
        <CardContent className="pt-5 sm:pt-6">
          {tasks.isPending ? (
            <SkeletonRows rows={4} />
          ) : tasks.isError ? (
            <div className="space-y-3">
              <Callout tone="danger">{tasks.error.message || t("factory.loadFailed")}</Callout>
              <Button variant="outline" size="sm" onClick={() => tasks.refetch()}>
                {t("factory.retry")}
              </Button>
            </div>
          ) : rows.length === 0 ? (
            filtered ? (
              <EmptyState
                icon={FactoryIcon}
                title={t("factory.empty.filteredTitle")}
                description={t("factory.empty.filteredBody")}
                action={
                  <Button
                    variant="outline"
                    onClick={() => {
                      setTaskStatus(ANY);
                      setRepo(ANY);
                    }}
                  >
                    {t("factory.filter.clear")}
                  </Button>
                }
              />
            ) : (
              <EmptyState
                icon={FactoryIcon}
                title={t("factory.empty.title")}
                description={t(canCreate ? "factory.empty.body" : "factory.empty.bodyReadOnly")}
                action={
                  canCreate ? (
                    <Button onClick={openNew}>
                      <PlusIcon aria-hidden className="size-4" />
                      {t("factory.new.button")}
                    </Button>
                  ) : undefined
                }
              />
            )
          ) : (
            <>
              <Table>
                <THead>
                  <TR>
                    <TH>{t("factory.col.task")}</TH>
                    <TH>{t("factory.col.status")}</TH>
                    <TH className="hidden md:table-cell">{t("factory.col.repos")}</TH>
                    <TH className="hidden md:table-cell">{t("factory.col.accountable")}</TH>
                    <TH className="hidden md:table-cell">{t("factory.col.updated")}</TH>
                  </TR>
                </THead>
                <TBody>
                  {rows.map((task) => (
                    <TR key={task.id}>
                      <TD className="max-w-[28rem]">
                        <Link
                          href={`/factory/${task.id}`}
                          className="block font-medium hover:underline"
                        >
                          {task.external_key && (
                            <span className="mr-2 font-mono text-xs text-[var(--color-muted-foreground)]">
                              {task.external_key}
                            </span>
                          )}
                          {task.title}
                        </Link>
                        {/* Below md the secondary columns are stacked here
                            instead of hiding behind a sideways scroll. */}
                        <dl className="mt-1 space-y-0.5 text-xs text-[var(--color-muted-foreground)] md:hidden">
                          <div className="flex gap-1">
                            <dt className="shrink-0">{t("factory.col.repos")}:</dt>
                            <dd className="min-w-0 break-words">{task.repo_slugs.map(repoName).join(", ") || "—"}</dd>
                          </div>
                          <div className="flex gap-1">
                            <dt className="shrink-0">{t("factory.col.accountable")}:</dt>
                            <dd className="min-w-0 break-words">{task.accountable_user?.name ?? "—"}</dd>
                          </div>
                          <div className="flex gap-1">
                            <dt className="shrink-0">{t("factory.col.updated")}:</dt>
                            <dd>{formatDateTime(task.updated_at)}</dd>
                          </div>
                        </dl>
                      </TD>
                      <TD>
                        <TaskStatusPill task={task} />
                      </TD>
                      <TD className="hidden text-[var(--color-muted-foreground)] md:table-cell">
                        {task.repo_slugs.map(repoName).join(", ") || "—"}
                      </TD>
                      <TD className="hidden md:table-cell">{task.accountable_user?.name ?? "—"}</TD>
                      <TD className="hidden whitespace-nowrap text-[var(--color-muted-foreground)] md:table-cell">
                        {formatDateTime(task.updated_at)}
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
              {tasks.hasNextPage && (
                <div className="flex justify-center pt-4">
                  <Button
                    variant="outline"
                    onClick={() => tasks.fetchNextPage()}
                    loading={tasks.isFetchingNextPage}
                  >
                    {t("factory.loadMore")}
                  </Button>
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>

      {canCreate && <NewTaskDialog
        open={creating}
        onOpenChange={setCreating}
        status={status}
        returnFocusTo={opener}
      />}
    </Shell>
  );
}
