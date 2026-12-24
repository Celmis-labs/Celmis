"use client";

/**
 * The factory overview: what needs a person, what runs, what is blocked and
 * what the week cost (the strip), then the complex tasks, each one card of
 * where it is on its way to production, time left and money. It answers
 * "what is going on, what is next, what needs me" without opening anything.
 */

import Link from "next/link";
import {
  BanIcon, CircleDollarSignIcon, HandIcon, LayersIcon, LoaderIcon, OctagonAlertIcon,
} from "lucide-react";

import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { StatTile, StatTileGrid } from "@/components/ui/stat-tile";
import { StatusPill } from "@/components/ui/status";
import { FloatingTooltip } from "@/components/ui/tooltip";
import {
  AUTONOMY_KEY, HARD_STOP_KEY, PROGRESS_STAGES, STAGE_KEY, endStatus, hoursRange,
  stageIndex, whatKey,
  type AutonomyLevel, type ComplexTaskSummary, type FactoryMoney,
  type FactoryOverview, type HardStop, type OverviewItem,
} from "@/lib/factory-complex";
import { usd, type AutonomySource } from "@/lib/factory";
import { formatDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

type T = ReturnType<typeof useT>;

/** How many lines each list of the "Now" panel shows before "and N more". */
const LIST_LIMIT = 5;

export function OverviewStrip({ overview, loading }: { overview?: FactoryOverview; loading: boolean }) {
  const t = useT();
  const needs = overview?.needs_you.length ?? 0;
  const running = overview?.running.length ?? 0;
  const blocked = overview?.blocked.length ?? 0;
  const local = overview?.running.filter((r) => r.placement === "local").length ?? 0;
  const week = overview?.week ?? null;
  const over = week?.cap_usd != null && week.spent_usd >= week.cap_usd;
  const near = week?.cap_usd != null && week.spent_usd >= week.cap_usd * 0.8;
  return (
    <StatTileGrid>
      <StatTile
        label={t("factory.overview.needsYou")}
        value={needs}
        loading={loading}
        tone={needs > 0 ? "warning" : "neutral"}
        status={needs > 0 ? { icon: HandIcon, word: t("factory.overview.needsYouWord") } : undefined}
        note={needs === 0 ? t("factory.overview.nothingWaits") : undefined}
      />
      <StatTile
        label={t("factory.overview.running")}
        value={running}
        loading={loading}
        tone="info"
        status={running > 0
          ? { icon: LoaderIcon, word: t("factory.overview.runningWhere", { server: running - local, local }) }
          : undefined}
      />
      <StatTile
        label={t("factory.overview.blocked")}
        value={blocked}
        loading={loading}
        tone={blocked > 0 ? "danger" : "neutral"}
        status={blocked > 0 ? { icon: BanIcon, word: t("factory.overview.blockedWord") } : undefined}
      />
      <StatTile
        label={t("factory.overview.week")}
        value={week ? usd(week.spent_usd) : "—"}
        loading={loading}
        tone={over ? "danger" : "warning"}
        status={near ? { icon: CircleDollarSignIcon, word: t(over ? "factory.overview.overCap" : "factory.overview.nearCap") } : undefined}
        note={<WeekNote week={week} />}
      />
    </StatTileGrid>
  );
}

function WeekNote({ week }: { week: FactoryMoney | null }) {
  const t = useT();
  if (!week) return <>{t("factory.overview.weekUnknown")}</>;
  return (
    <span className="flex flex-col">
      <span>{week.cap_usd != null ? t("factory.overview.ofCap", { cap: usd(week.cap_usd) }) : t("factory.overview.noCap")}</span>
      {!!week.subscription_usd && (
        <span>{t("factory.overview.subscription", { amount: usd(week.subscription_usd) })}</span>
      )}
    </span>
  );
}

/** "Needs you", "Running" and "Blocked", side by side; a list with nothing in
 *  it is left out, and with all three empty the panel is not drawn. */
export function NowPanel({ overview, blockedAction }: {
  overview: Pick<FactoryOverview, "needs_you" | "running" | "blocked">;
  /** What a blocked line offers (a failed run: run it again). */
  blockedAction?: (item: OverviewItem) => React.ReactNode;
}) {
  const t = useT();
  const lists = ([
    ["needs_you", t("factory.overview.needsYou"), overview.needs_you],
    ["running", t("factory.overview.running"), overview.running],
    ["blocked", t("factory.overview.blocked"), overview.blocked],
  ] as const).filter(([, , items]) => items.length > 0);
  if (lists.length === 0) return null;
  return (
    <div className={cn("grid gap-4", lists.length > 1 && "md:grid-cols-2", lists.length > 2 && "lg:grid-cols-3")}>
      {lists.map(([id, title, items]) => (
        <Card key={id}>
          <CardContent className="pt-4 sm:pt-5">
            <h2 className="mb-2 text-sm font-semibold">{title}</h2>
            <ul className="divide-y divide-[var(--color-border)]">
              {items.slice(0, LIST_LIMIT).map((item) => (
                <NowLine
                  key={`${id}-${item.task_id}-${item.what}`}
                  list={id}
                  item={item}
                  action={id === "blocked" ? blockedAction?.(item) : undefined}
                />
              ))}
            </ul>
            {items.length > LIST_LIMIT && (
              <p className="pt-2 text-xs text-[var(--color-muted-foreground)]">
                {t("factory.overview.more", { count: items.length - LIST_LIMIT })}
              </p>
            )}
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

export function NowLine({ list, item, showParent = true, action }: {
  list: "needs_you" | "running" | "blocked";
  item: OverviewItem;
  showParent?: boolean;
  action?: React.ReactNode;
}) {
  const t = useT();
  const key = whatKey(list, item.what);
  const where = list === "running" && item.placement
    ? t(item.placement === "local" ? "factory.placement.local" : "factory.placement.server")
    : null;
  return (
    <li className="py-2 first:pt-0 last:pb-0">
      <Link
        href={`/factory/${encodeURIComponent(item.task_id)}`}
        className="block min-w-0 rounded-sm text-sm font-medium hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
      >
        {item.title}
      </Link>
      <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-[var(--color-muted-foreground)]">
        {key && <span className="font-medium text-[var(--color-foreground)]">{t(key)}</span>}
        {/* The same attempt, on from what earlier runs handed back at their
            run budget: not a new try. */}
        {list === "running" && item.budget_step != null && item.budget_step >= 2 && (
          <span>{t("factory.progress.budgetStep", { n: item.budget_step })}</span>
        )}
        {item.hard_stop && <HardStopMark stop={item.hard_stop} />}
        {where && <span>{where}</span>}
        {showParent && item.parent_title && item.parent_title !== item.title && (
          <span className="min-w-0 truncate">{item.parent_title}</span>
        )}
        <span>{formatDateTime(item.since)}</span>
      </p>
      {action && <div className="mt-1.5">{action}</div>}
    </li>
  );
}

/** A hard stop: it waits for a person at every autonomy level. */
export function HardStopMark({ stop }: { stop: HardStop }) {
  const t = useT();
  return (
    <span
      className="inline-flex items-center gap-1 font-medium text-[var(--color-attention)]"
      title={t("factory.hardStop.title")}
    >
      <OctagonAlertIcon aria-hidden className="size-3.5" />
      {t(HARD_STOP_KEY[stop] ?? "factory.hardStop.title")}
    </span>
  );
}

/** "Autonomy L1", with what the level means on hover and on focus. The
 *  bubble is painted into <body>: the chip sits in places that clip (a
 *  header's badge is cut to its line). */
const SOURCE_KEY: Record<AutonomySource, string> = {
  task: "factory.autonomy.sourceTask",
  parent: "factory.autonomy.sourceParent",
  workspace: "factory.autonomy.sourceWorkspace",
};

/** The level a task runs at and, given `source`, where that level comes
 *  from: the task's own setting, its complex task's, or the workspace's. */
export function AutonomyChip({ level, source }: { level: AutonomyLevel; source?: AutonomySource | null }) {
  const t = useT();
  const from = source && SOURCE_KEY[source] ? t(SOURCE_KEY[source]) : null;
  const chip = from
    ? t("factory.autonomy.chipFrom", { level, source: from })
    : t("factory.autonomy.chip", { level });
  const meaning = t(AUTONOMY_KEY[level]);
  return (
    <FloatingTooltip label={meaning} side="bottom">
      <span
        tabIndex={0}
        aria-label={`${chip}. ${meaning}`}
        className="inline-flex items-center whitespace-nowrap rounded-full border border-[var(--color-border)] px-2 py-0.5 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
      >
        {chip}
      </span>
    </FloatingTooltip>
  );
}

/** "≈ 3–6 h, plus about 2 h waiting for people", or why there is no number. */
/** The time to production; "stopped" while something stops the task until
 *  a person acts (the server sends no estimate then). */
/** Stages a complex task does not leave: nothing is ahead of it to estimate,
 *  and no limit is left to spend against. */
const ENDED_STAGES = new Set(["done", "rolled_back", "cancelled"]);

/** When the task reaches production. An ended task has no time ahead: "Done"
 *  once it is there, a dash when it never will be, whatever `eta` says. */
export function etaText(
  t: T,
  { eta, stopped, stage }: Pick<ComplexTaskSummary, "eta" | "stopped" | "stage">,
): string {
  if (stage === "done") return t(STAGE_KEY.done);
  if (ENDED_STAGES.has(stage)) return "—";
  if (stopped) return t("factory.eta.stopped");
  if (!eta || eta.basis === "no_history" || eta.low_hours == null || eta.high_hours == null) {
    return eta && eta.gates_left > 0
      ? t("factory.eta.unknownGates", { gates: eta.gates_left })
      : t("factory.eta.unknown");
  }
  const unit = { min: t("factory.eta.min"), h: t("factory.eta.h"), d: t("factory.eta.d") };
  const range = hoursRange(eta.low_hours, eta.high_hours, unit);
  return eta.people_hours
    ? t("factory.eta.rangePeople", { range, people: hoursRange(eta.people_hours, eta.people_hours, unit) })
    : t("factory.eta.range", { range });
}

/** What the task spent, against its limit while one still applies. An ended
 *  task is held to none, so the sum stands alone. */
export function moneyText(t: T, m: FactoryMoney, stage?: string): string {
  return m.cap_usd != null && !(stage && ENDED_STAGES.has(stage))
    ? t("factory.money.ofCap", { spent: usd(m.spent_usd), cap: usd(m.cap_usd) })
    : usd(m.spent_usd);
}

export function stageLabel(t: T, stage: string): string {
  const key = STAGE_KEY[stage];
  return key ? t(key) : stage;
}

/** "Stage 3 of 8: Building". */
export function stageSentence(t: T, stage: string): string {
  return t("factory.progress.stageOf", {
    n: stageIndex(stage) + 1, total: PROGRESS_STAGES.length, stage: stageLabel(t, stage),
  });
}

/**
 * The way to production: the stage in words over a row of segments, one per
 * stage, the passed ones filled, the current one marked (a rolled-back
 * task's in the failure colour). The steps of the building stage are a
 * count of their own on the right, so the two scales are not mixed.
 */
export function StageTrack({ task, labels = false, className }: {
  task: Pick<ComplexTaskSummary, "stage" | "steps_done" | "steps_total" | "stopped">;
  /** Name every stage under its segment (from sm up). */
  labels?: boolean;
  className?: string;
}) {
  const t = useT();
  const at = stageIndex(task.stage);
  const done = task.stage === "done";
  const failed = task.stage === "rolled_back";
  // Stopped until a person acts: the stage it stands at is not moving.
  const stopped = !!task.stopped && !done && !failed;
  return (
    <div className={cn("space-y-1.5", className)}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 text-xs">
        <span className="font-medium">{stageSentence(t, task.stage)}</span>
        {task.steps_total > 0 && (
          <span className="tabular-nums text-[var(--color-muted-foreground)]">
            {t("factory.complex.stepsMerged", { done: task.steps_done, total: task.steps_total })}
          </span>
        )}
      </div>
      <ol aria-hidden className="grid grid-cols-8 gap-1">
        {PROGRESS_STAGES.map((s, i) => {
          const past = done || i < at;
          const current = !done && i === at;
          return (
            <li key={s} className="min-w-0">
              <span
                className={cn(
                  "block h-1.5 rounded-full",
                  past && "bg-[var(--color-status-success)]",
                  current && (failed ? "bg-[var(--color-status-failed)]"
                    : stopped ? "bg-[var(--color-attention)]" : "bg-[var(--color-primary)]"),
                  !past && !current && "bg-[var(--color-muted)] ring-1 ring-inset ring-[var(--color-border)]",
                )}
              />
              {labels && (
                <span
                  className={cn(
                    "mt-1.5 hidden truncate text-2xs sm:block",
                    current ? "font-semibold text-[var(--color-foreground)]" : "text-[var(--color-muted-foreground)]",
                  )}
                >
                  {stageLabel(t, s)}
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** The stage as a plain word; a stage that ended as its state (done, rolled
 *  back, cancelled). Whether a person is wanted is said apart. */
export function StageBadge({ stage, stopped = false }: { stage: string; stopped?: boolean }) {
  const t = useT();
  const ended = endStatus(stage);
  if (ended) return <StatusPill status={ended} label={stageLabel(t, stage)} icon />;
  if (stopped) {
    return <StatusPill status="waiting" label={t("factory.complex.stoppedAt", { stage: stageLabel(t, stage) })} icon />;
  }
  return (
    <span className="inline-flex items-center whitespace-nowrap rounded-full border border-[var(--color-border)] bg-[var(--color-muted)] px-2 py-0.5 text-xs font-medium text-[var(--color-muted-foreground)]">
      {stageLabel(t, stage)}
    </span>
  );
}

export function ComplexList({ tasks }: { tasks: ComplexTaskSummary[] }) {
  const t = useT();
  if (tasks.length === 0) {
    return (
      <Card>
        <CardContent className="pt-5 sm:pt-6">
          <EmptyState icon={LayersIcon} title={t("factory.complex.emptyTitle")} description={t("factory.complex.emptyBody")} />
        </CardContent>
      </Card>
    );
  }
  return (
    <ul className="space-y-3">
      {tasks.map((c) => <ComplexRow key={c.id} task={c} />)}
    </ul>
  );
}

function ComplexRow({ task }: { task: ComplexTaskSummary }) {
  const t = useT();
  return (
    <li>
      <Card className="transition-colors hover:border-[var(--color-border-strong)]">
        <CardContent className="space-y-3 pt-4 sm:pt-5">
          <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
            <div className="min-w-0 flex-1 basis-64">
              <Link
                href={`/factory/${encodeURIComponent(task.id)}`}
                className="rounded-sm font-medium hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
              >
                {task.title}
              </Link>
              <p className="mt-0.5 line-clamp-1 text-sm text-[var(--color-muted-foreground)]">{task.goal}</p>
            </div>
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              {task.needs_you > 0 && (
                <StatusPill status="waiting" label={t("factory.complex.needsYou", { count: task.needs_you })} icon />
              )}
              {endStatus(task.stage) && <StageBadge stage={task.stage} />}
              <AutonomyChip level={task.autonomy} />
            </div>
          </div>
          <StageTrack task={task} />
          {task.hard_stop && (
            <p className="text-xs"><HardStopMark stop={task.hard_stop} /></p>
          )}
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs sm:grid-cols-4">
            <Fact label={t("factory.complex.eta")} value={etaText(t, task)} />
            <Fact
              label={t("factory.complex.spent")}
              value={moneyText(t, task.money, task.stage)}
              sub={task.money.subscription_usd
                ? t("factory.overview.subscription", { amount: usd(task.money.subscription_usd) })
                : undefined}
            />
            <Fact label={t("factory.complex.blockers")} value={String(task.blockers)} danger={task.blockers > 0} />
            <Fact label={t("factory.complex.activity")} value={formatDateTime(task.last_activity_at)} />
          </dl>
        </CardContent>
      </Card>
    </li>
  );
}

export function Fact({ label, value, sub, danger }: { label: string; value: string; sub?: string; danger?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="text-[var(--color-muted-foreground)]">{label}</dt>
      <dd className={cn("font-medium tabular-nums", danger && "text-[var(--color-destructive)]")}>{value}</dd>
      {sub && <dd className="text-[var(--color-muted-foreground)]">{sub}</dd>}
    </div>
  );
}
