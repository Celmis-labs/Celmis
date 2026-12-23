"use client";

/**
 * /factory — the Software Factory at a glance (design §7.1, §7.2a; the
 * factory brief of 23.12).
 *
 * The strip says what needs a person, what runs, what is blocked and what the
 * week cost; the panel under it lists them. Then the complex tasks, each on
 * its way to a verified deploy, and the other tasks in a tab beside them. A
 * server that has no complex tasks yet draws the strip from the task list and
 * the table alone.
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

import { Suspense, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { EllipsisIcon, PlusIcon } from "lucide-react";

import {
  FactoryGate, LicenceBanner, Shell, TrialStrip,
} from "@/app/(app)/factory/_components/states";
import {
  AutonomyChip, ComplexList, NowPanel, OverviewStrip,
} from "@/app/(app)/factory/_components/overview";
import { SettingsDialog } from "@/app/(app)/factory/_components/settings-dialog";
import { TaskList } from "@/app/(app)/factory/_components/task-list";
import { EngineChoice } from "@/ee/factory/engine-choice";
import { PolicyForm } from "@/ee/factory/policy-form";
import { NewTaskDialog } from "@/ee/factory/new-task-dialog";
import { RetryButton } from "@/ee/factory/retry-task";
import { TrackerSettings } from "@/ee/factory/tracker-settings";
import { WorkspaceSwitch } from "@/ee/factory/workspace-switch";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { canCreateTask, type FactoryStatusDoc } from "@/lib/factory";
import { useFactoryOverview } from "@/lib/factory-complex";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export default function FactoryPage() {
  // useSearchParams needs a Suspense boundary on a statically rendered page.
  return (
    <Suspense fallback={null}>
      <FactoryGate>{(status) => <Overview status={status} />}</FactoryGate>
    </Suspense>
  );
}

function Overview({ status }: { status: FactoryStatusDoc }) {
  const t = useT();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const overview = useFactoryOverview();
  const [creating, setCreating] = useState(false);
  // On a phone the settings-like actions fold behind "⋯" so the work comes
  // first. They stay mounted (hidden, not removed): a dialog one of them has
  // open lives on.
  const [more, setMore] = useState(false);
  // The button that opened the dialog gets focus back when it closes.
  const opener = useRef<HTMLButtonElement | null>(null);
  const openNew = (e: React.MouseEvent<HTMLButtonElement>) => {
    opener.current = e.currentTarget;
    setCreating(true);
  };
  const canCreate = canCreateTask(status);

  const complex = overview.data?.complex ?? null;
  const tab = params?.get("tab") === "tasks" ? "tasks" : "complex";
  const setTab = (v: string) => {
    const q = new URLSearchParams(params?.toString());
    if (v === "tasks") q.set("tab", "tasks");
    else q.delete("tab");
    const qs = q.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  };

  return (
    <Shell
      badge={overview.data?.autonomy ? <AutonomyChip level={overview.data.autonomy} /> : undefined}
      actions={
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button
            variant="outline"
            size="icon"
            className="sm:hidden"
            aria-expanded={more}
            aria-controls="factory-more-actions"
            aria-label={t("ui.frame.header.moreActions")}
            onClick={() => setMore((v) => !v)}
          >
            <EllipsisIcon aria-hidden className="size-4" />
          </Button>
          <div
            id="factory-more-actions"
            className={cn("flex flex-wrap items-center justify-end gap-2 max-sm:order-last max-sm:w-full", !more && "max-sm:hidden")}
          >
            <TrackerSettings status={status} />
            {status.can_grant && status.licensed && (
              <SettingsDialog defaultOpen={params?.get("settings") === "1"}>
                <EngineChoice status={status} />
                <PolicyForm status={status} />
              </SettingsDialog>
            )}
            <WorkspaceSwitch status={status} />
            <Link href="/factory/runners" className={buttonVariants({ variant: "outline" })}>
              {t("factory.runner.list.title")}
            </Link>
          </div>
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

      <OverviewStrip overview={overview.data} loading={overview.isPending} />
      {overview.isError && (
        <Callout tone="danger">{overview.error.message || t("factory.loadFailed")}</Callout>
      )}
      {overview.data && (
        <NowPanel
          overview={overview.data}
          blockedAction={(item) => item.what === "failed_run" || item.what === "cancelled_step"
            ? (
              <RetryButton
                taskId={item.task_id}
                canReview={item.can_review}
                status={status}
                from={item.what === "cancelled_step" ? "implement-or-start" : "start"}
              />
            )
            // Nothing to press: the run starts once a server runner is up.
            // Who decides the task's gates is told how one is started.
            : item.what === "no_server_runner" && item.can_review === true
              ? (
                <p className="text-xs text-[var(--color-muted-foreground)]">
                  {t("factory.blocker.noRunnerHint")}{" "}
                  <code className="rounded bg-[var(--color-muted)] px-1 py-0.5 font-mono">
                    docker compose up -d factory-runner
                  </code>
                </p>
              )
              : null}
        />
      )}

      {complex === null ? (
        <TaskList canCreate={canCreate} openNew={openNew} />
      ) : (
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList aria-label={t("factory.overview.tabs")} className="max-w-full self-start justify-start overflow-x-auto">
            <TabsTrigger value="complex">
              {t("factory.overview.tabComplex", { count: complex.length })}
            </TabsTrigger>
            <TabsTrigger value="tasks">
              {t("factory.overview.tabTasks", { count: overview.data?.standalone_tasks ?? 0 })}
            </TabsTrigger>
          </TabsList>
          <TabsContent value="complex">
            <ComplexList tasks={complex} />
          </TabsContent>
          <TabsContent value="tasks">
            <TaskList canCreate={canCreate} openNew={openNew} />
          </TabsContent>
        </Tabs>
      )}

      {/* Room for the assistant's round button over the lower right corner. */}
      <div aria-hidden className="h-12" />

      {canCreate && <NewTaskDialog
        open={creating}
        onOpenChange={setCreating}
        status={status}
        returnFocusTo={opener}
      />}
    </Shell>
  );
}
