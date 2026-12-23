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
import {
  AUTONOMY_KEY, HARD_STOP_KEY, PROGRESS_STAGES, STAGE_KEY, complexRunStatus, hoursText,
  stageIndex, whatKey,
  type AutonomyLevel, type ComplexTaskSummary, type FactoryEta, type FactoryMoney,
  type FactoryOverview, type HardStop, type OverviewItem,
} from "@/lib/factory-complex";
import { usd } from "@/lib/factory";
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
export function NowPanel({ overview }: { overview: Pick<FactoryOverview, "needs_you" | "running" | "blocked"> }) {
  const t = useT();
  const lists = ([
    ["needs_you", t("factory.overview.needsYou"), overview.needs_you],
    ["running", t("factory.overview.running"), overview.running],
    ["blocked", t("factory.overview.blocked"), overview.blocked],
  ] as const).filter(([, , items]) => items.length > 0);
  if (lists.length === 0) return null;
  return (
    <div className={cn("grid gap-4", lists.length > 1 && "md:grid-cols-2", lists.length > 2 && "xl:grid-cols-3")}>
      {lists.map(([id, title, items]) => (
        <Card key={id}>
          <CardContent className="pt-4">
            <h2 className="mb-2 text-sm font-semibold">{title}</h2>
            <ul className="divide-y divide-[var(--color-border)]">
              {items.slice(0, LIST_LIMIT).map((item) => (
                <NowLine key={`${id}-${item.task_id}-${item.what}`} list={id} item={item} />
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

export function NowLine({ list, item, showParent = true }: {
  list: "needs_you" | "running" | "blocked";
  item: OverviewItem;
  showParent?: boolean;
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
        {item.hard_stop && <HardStopMark stop={item.hard_stop} />}
        {where && <span>{where}</span>}
        {showParent && item.parent_title && item.parent_title !== item.title && (
          <span className="min-w-0 truncate">{item.parent_title}</span>
        )}
        <span>{formatDateTime(item.since)}</span>
      </p>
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

export function AutonomyChip({ level }: { level: AutonomyLevel }) {
  const t = useT();
  return (
    <span
      className="inline-flex items-center rounded-full border border-[var(--color-border)] px-2 py-0.5 font-mono text-2xs font-semibold"
      title={t(AUTONOMY_KEY[level])}
    >
      {level}
      <span className="sr-only">: {t(AUTONOMY_KEY[level])}</span>
    </span>
  );
}

/** "≈ 3–6 h, plus about 2 h waiting for people", or why there is no number. */
export function etaText(t: T, eta: FactoryEta | null): string {
  if (!eta || eta.basis === "no_history" || eta.low_hours == null || eta.high_hours == null) {
    return eta && eta.gates_left > 0
      ? t("factory.eta.unknownGates", { gates: eta.gates_left })
      : t("factory.eta.unknown");
  }
  const unit = { min: t("factory.eta.min"), h: t("factory.eta.h"), d: t("factory.eta.d") };
  const low = hoursText(eta.low_hours, unit);
  const high = hoursText(eta.high_hours, unit);
  const range = low === high ? low : `${low}–${high}`;
  return eta.people_hours
    ? t("factory.eta.rangePeople", { range, people: hoursText(eta.people_hours, unit) })
    : t("factory.eta.range", { range });
}

export function moneyText(t: T, m: FactoryMoney): string {
  return m.cap_usd != null
    ? t("factory.money.ofCap", { spent: usd(m.spent_usd), cap: usd(m.cap_usd) })
    : usd(m.spent_usd);
}

export function stageLabel(t: T, stage: string): string {
  const key = STAGE_KEY[stage];
  return key ? t(key) : stage;
}

/** "Building · 2 of 6 steps" for the building stage, the stage's word else. */
export function stageSentence(t: T, c: Pick<ComplexTaskSummary, "stage" | "steps_done" | "steps_total">): string {
  const word = stageLabel(t, c.stage);
  return c.stage === "building" && c.steps_total > 0
    ? t("factory.progress.buildingSteps", { stage: word, done: c.steps_done, total: c.steps_total })
    : word;
}

/**
 * The way to production as a row of segments, one per stage: the stages
 * passed filled, the current one marked, a rolled-back task's last segment
 * in the failure colour. One image with the sentence as its name, so a
 * screen reader hears "Building · 2 of 6 steps", not eight shapes.
 */
export function StageTrack({ task, className }: {
  task: Pick<ComplexTaskSummary, "stage" | "steps_done" | "steps_total" | "needs_you" | "hard_stop">;
  className?: string;
}) {
  const t = useT();
  const at = stageIndex(task.stage);
  const done = task.stage === "done";
  const failed = task.stage === "rolled_back";
  const waiting = !!task.hard_stop || task.needs_you > 0;
  return (
    <div role="img" aria-label={stageSentence(t, task)} className={cn("flex gap-1", className)}>
      {PROGRESS_STAGES.map((s, i) => {
        const past = done || i < at;
        const current = !done && i === at;
        return (
          <span
            key={s}
            title={stageLabel(t, s)}
            className={cn(
              "h-1.5 flex-1 rounded-full",
              past && "bg-[var(--color-status-success)]",
              current && (failed
                ? "bg-[var(--color-status-failed)]"
                : waiting ? "bg-[var(--color-attention)]" : "bg-[var(--color-primary)]"),
              !past && !current && "bg-[var(--color-muted)] ring-1 ring-inset ring-[var(--color-border)]",
            )}
          />
        );
      })}
    </div>
  );
}

export function ComplexStatusPill({ task }: { task: Pick<ComplexTaskSummary, "stage" | "needs_you" | "hard_stop" | "steps_done" | "steps_total"> }) {
  const t = useT();
  return <StatusPill status={complexRunStatus(task)} label={stageSentence(t, task)} icon />;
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
        <CardContent className="space-y-3 pt-4">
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
            <div className="flex shrink-0 flex-wrap items-center gap-2">
              <AutonomyChip level={task.autonomy} />
              {task.needs_you > 0 && (
                <StatusPill status="waiting" label={t("factory.complex.needsYou", { count: task.needs_you })} icon />
              )}
              <ComplexStatusPill task={task} />
            </div>
          </div>
          <StageTrack task={task} />
          {task.hard_stop && (
            <p className="text-xs"><HardStopMark stop={task.hard_stop} /></p>
          )}
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs sm:grid-cols-4">
            <Fact label={t("factory.complex.eta")} value={etaText(t, task.eta)} />
            <Fact
              label={t("factory.complex.spent")}
              value={moneyText(t, task.money)}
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
