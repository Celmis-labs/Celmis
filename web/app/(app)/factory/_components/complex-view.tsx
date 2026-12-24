"use client";

/**
 * A complex task's page: where it is on its way to a verified deploy, what
 * runs now, the next decision a person makes, and its steps in the order they
 * merge. The rail keeps the four things the pipeline writes as it goes:
 * decisions (ADRs), blockers, nuances and docs, a few lines each.
 *
 * The default tab answers "what is happening, what is next, what needs me";
 * the research, the decisions in full and the log are a tab away.
 */

import { createContext, useContext, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeftIcon, ArrowRightIcon, HandIcon, OctagonAlertIcon } from "lucide-react";

import {
  AutonomyChip, Fact, HardStopMark, NowLine, StageBadge, StageTrack, etaText, moneyText,
  stageLabel,
} from "@/app/(app)/factory/_components/overview";
import { TaskStatusPill } from "@/app/(app)/factory/_components/parts";
import { Markdown } from "@/components/markdown";
import { PageHeader, PageShell } from "@/components/page-shell";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { DetailRail, DetailRailSection } from "@/components/ui/detail-rail";
import { EmptyState } from "@/components/ui/empty-state";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { safeHref, usd, useRepoNames } from "@/lib/factory";
import {
  AUTONOMY_KEY, SOURCE_KEY, whatKey,
  type ComplexArtefact, type ComplexTaskDetail,
} from "@/lib/factory-complex";
import { formatDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** Lines of each rail list shown before "Show all". */
const RAIL_LIMIT = 3;

/** A link of the page to itself (a blocker's "answer the questions" on the
 *  task that asks them) goes to the task's own decision on the Overview tab
 *  instead of reloading the page. */
const Here = createContext<{ href: string; jump: () => void } | null>(null);

const OWN_GATE = "own-gate";

export function ComplexView({ task, log, ownGate, ownWait, retryStep, autonomy }: {
  task: ComplexTaskDetail;
  /** The task's own autonomy switch, from the task's page (it decides who
   *  may); none, and the chip alone says the level. */
  autonomy?: React.ReactNode;
  /** The way to run a stopped step again, from the task's page (it decides
   *  who may); none, and the banner only says why the task waits. */
  retryStep?: (stepId: string) => React.ReactNode;
  /** The task's own run history, drawn in the Log tab. */
  log?: React.ReactNode;
  /** The task's own decision while it waits for a person (its questions, its
   *  spec or its steps), with its form, first on the Overview tab. */
  ownGate?: React.ReactNode;
  /** What that decision is, in words ("Answer the questions"). */
  ownWait?: string | null;
}) {
  const t = useT();
  // The ADRs in force first; superseded and rejected ones after them.
  const adrs = task.artefacts.filter((a) => a.kind === "adr").sort((a, b) => Number(ended(a)) - Number(ended(b)));
  const [tab, setTab] = useState("overview");
  // A jump to the task's own decision: the Overview tab opens on it.
  const [toGate, setToGate] = useState(0);
  useEffect(() => {
    if (tab !== "overview" || toGate === 0) return;
    const el = document.getElementById(OWN_GATE);
    el?.scrollIntoView({ block: "start", behavior: "smooth" });
    el?.focus({ preventScroll: true });
  }, [tab, toGate]);
  const here = {
    href: `/factory/${encodeURIComponent(task.id)}`,
    jump: () => {
      setTab("overview");
      setToGate((n) => n + 1);
    },
  };
  // An ADR chosen in the rail: the Decisions tab opens on it.
  const [adr, setAdr] = useState<string | null>(null);
  useEffect(() => {
    if (tab !== "decisions" || !adr) return;
    const el = document.getElementById(adrAnchor(adr));
    el?.scrollIntoView({ block: "start", behavior: "smooth" });
    el?.focus({ preventScroll: true });
  }, [tab, adr]);
  const openAdr = (id: string) => {
    setAdr(id);
    setTab("decisions");
  };
  return (
    // Room at the bottom for the assistant's round button, which floats over
    // the page's lower right corner.
    <Here.Provider value={ownGate ? here : null}>
      <PageShell width="wide" className="pb-24 sm:pb-24">
        <Link
          href="/factory"
          className="inline-flex items-center gap-1 text-sm text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)]"
        >
          <ArrowLeftIcon aria-hidden className="size-4" />
          {t("factory.back")}
        </Link>
        <PageHeader
          title={task.title}
          badge={
            <span className="inline-flex flex-wrap items-center gap-2">
              <StageBadge stage={task.stage} stopped={!!task.stopped} />
              <AutonomyChip level={task.autonomy} source={task.autonomy_source} />
            </span>
          }
        />
        {task.goal && <Goal text={task.goal} />}
        {task.stopped && <StoppedNote stopped={task.stopped} retryStep={retryStep} />}
        {autonomy}

        <Card>
          <CardContent className="space-y-4 pt-4 sm:pt-5">
            <StageTrack task={task} labels />
            {task.hard_stop && <p className="text-xs"><HardStopMark stop={task.hard_stop} /></p>}
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs sm:grid-cols-4">
              <Fact label={t("factory.complex.eta")} value={etaText(t, task)} />
              <Fact
                label={t("factory.complex.spent")}
                value={moneyText(t, task.money, task.stage)}
                sub={task.money.subscription_usd
                  ? t("factory.overview.subscription", { amount: usd(task.money.subscription_usd) })
                  : undefined}
              />
              <Fact
                label={t("factory.complex.steps")}
                value={task.steps_total > 0
                  ? t("factory.complex.stepsOf", { done: task.steps_done, total: task.steps_total })
                  : "—"}
              />
              <Fact label={t("factory.complex.autonomy")} value={t(AUTONOMY_KEY[task.autonomy])} />
            </dl>
          </CardContent>
        </Card>

        <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
          <Tabs value={tab} onValueChange={setTab} className="min-w-0 flex-1">
            {/* Left like every tab row; on a phone it scrolls sideways
                rather than cutting the last tab off. */}
            <TabsList aria-label={t("factory.complex.tabs")} className="max-w-full self-start justify-start overflow-x-auto">
              <TabsTrigger value="overview">{t("factory.complex.tabOverview")}</TabsTrigger>
              <TabsTrigger value="research">{t("factory.complex.tabResearch")}</TabsTrigger>
              <TabsTrigger value="decisions">{t("factory.complex.tabDecisions", { count: adrs.filter((a) => !ended(a)).length })}</TabsTrigger>
              <TabsTrigger value="log">{t("factory.complex.tabLog")}</TabsTrigger>
            </TabsList>
            <TabsContent value="overview" className="space-y-4">
              <NextForYou task={task} own={!!ownGate} />
              {ownGate && (
                <div id={OWN_GATE} tabIndex={-1} className="scroll-mt-20 space-y-4 focus:outline-none">
                  {ownGate}
                </div>
              )}
              <NowCard task={task} ownWait={ownWait} />
              <Steps task={task} />
            </TabsContent>
            <TabsContent value="research" className="space-y-4">
              <MarkdownCard title={t("factory.complex.contextBrief")} text={task.context_brief} />
              <MarkdownCard title={t("factory.complex.researchNote")} text={task.research_note} />
            </TabsContent>
            <TabsContent value="decisions" className="space-y-3">
              {adrs.length === 0
                ? <EmptyCard text={t("factory.complex.noDecisions")} />
                : adrs.map((a) => <AdrCard key={a.id} adr={a} />)}
            </TabsContent>
            <TabsContent value="log">
              {log ?? <EmptyCard text={t("factory.complex.noLog")} />}
            </TabsContent>
          </Tabs>
          <Rail artefacts={task.artefacts} onOpenAdr={openAdr} />
        </div>
      </PageShell>
    </Here.Provider>
  );
}

/** The task's goal as the markdown it was written in, a few lines of it
 *  until asked for all. */
function Goal({ text }: { text: string }) {
  const t = useT();
  const [all, setAll] = useState(false);
  const long = text.length > GOAL_LONG || text.split("\n").length > GOAL_LINES;
  return (
    <div className="-mt-2 space-y-1">
      <div className={cn(
        "text-sm text-[var(--color-muted-foreground)] [overflow-wrap:anywhere]",
        long && !all && "max-h-[4.5rem] overflow-hidden [mask-image:linear-gradient(to_bottom,black_60%,transparent)]",
      )}>
        <Markdown text={text} images="alt" baseLevel={3} />
      </div>
      {long && (
        <button
          type="button"
          aria-expanded={all}
          onClick={() => setAll((v) => !v)}
          className="rounded-sm text-xs text-[var(--color-primary)] underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
        >
          {all ? t("factory.complex.showFewer") : t("factory.complex.goalMore")}
        </button>
      )}
    </div>
  );
}

/** A goal longer than this is folded to its first lines. */
const GOAL_LONG = 240;
const GOAL_LINES = 3;

/** `own`: the decision is the task's own and its form follows right under
 *  this line, so there is nothing to open. */
function NextForYou({ task, own }: { task: ComplexTaskDetail; own: boolean }) {
  const t = useT();
  const gate = task.next_gate;
  if (!gate) return null;
  const here = own && gate.task_id === task.id;
  const key = whatKey("needs_you", gate.what);
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-xl border border-[var(--color-attention)]/40 bg-[var(--color-attention-soft)] p-4">
      <HandIcon aria-hidden className="size-5 shrink-0 text-[var(--color-attention)]" />
      <div className="min-w-0 flex-1 basis-56">
        <p className="text-sm font-semibold">{t("factory.complex.nextForYou")}</p>
        <p className="text-sm">
          {key && <span className="font-medium">{t(key)}: </span>}
          {gate.title}
        </p>
        {gate.hard_stop && <p className="mt-1 text-xs"><HardStopMark stop={gate.hard_stop} /></p>}
      </div>
      {!here && (
        <Link href={`/factory/${encodeURIComponent(gate.task_id)}`} className={buttonVariants({ size: "sm" })}>
          {t("factory.complex.open")}
          <ArrowRightIcon aria-hidden className="size-4" />
        </Link>
      )}
    </div>
  );
}

/** What runs now; when nothing does because a person is next, says so. */
function NowCard({ task, ownWait }: { task: ComplexTaskDetail; ownWait?: string | null }) {
  const t = useT();
  const gateKey = task.next_gate ? whatKey("needs_you", task.next_gate.what) : null;
  const waits = ownWait ?? (task.next_gate ? (gateKey ? t(gateKey) : task.next_gate.title) : null);
  return (
    <Card>
      <CardHeader><CardTitle>{t("factory.complex.now")}</CardTitle></CardHeader>
      <CardContent>
        {task.now.length === 0 ? (
          <p className="text-sm text-[var(--color-muted-foreground)]">
            {waits ? t("factory.complex.waitingForYou", { what: waits }) : t("factory.complex.nothingRuns")}
          </p>
        ) : (
          <ul className="divide-y divide-[var(--color-border)]">
            {task.now.map((item) => (
              <NowLine key={`${item.task_id}-${item.what}`} list="running" item={item} showParent={false} />
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

/** A step's statuses whose reason says something a person reads: waiting
 *  to start again, failed or cancelled. */
const STEP_REASON = new Set(["new", "failed", "cancelled"]);

function Steps({ task }: { task: ComplexTaskDetail }) {
  const t = useT();
  const repoName = useRepoNames();
  // The step's number in the plan's split when the server gives it.
  const number = new Map(task.steps.map((s, i) => [s.id, s.index ?? i + 1]));
  return (
    <Card>
      <CardHeader><CardTitle>{t("factory.complex.stepsTitle")}</CardTitle></CardHeader>
      <CardContent>
        {task.steps.length === 0 ? (
          <p className="text-sm text-[var(--color-muted-foreground)]">
            {t("factory.complex.noStepsYet", { stage: stageLabel(t, "building") })}
          </p>
        ) : (
          <ol className="divide-y divide-[var(--color-border)]">
            {task.steps.map((s, i) => {
              const after = s.depends_on.map((d) => number.get(d)).filter((n): n is number => !!n);
              return (
                <li key={s.id} className="flex flex-wrap items-start gap-x-3 gap-y-1 py-2.5 first:pt-0 last:pb-0">
                  <span className="mt-0.5 w-5 shrink-0 text-right font-mono text-xs tabular-nums text-[var(--color-muted-foreground)]">
                    {s.index ?? i + 1}
                  </span>
                  <div className="min-w-0 flex-1 basis-48">
                    <Link
                      href={`/factory/${encodeURIComponent(s.id)}`}
                      className="rounded-sm text-sm font-medium hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
                    >
                      {s.title}
                    </Link>
                    <p className="mt-0.5 flex flex-wrap gap-x-2 text-xs text-[var(--color-muted-foreground)]">
                      <span>{s.repo_slugs.map(repoName).join(", ")}</span>
                      {after.length > 0 && (
                        <span>{t("factory.complex.after", { steps: after.map((n) => `#${n}`).join(", ") })}</span>
                      )}
                      {s.hard_stop && <HardStopMark stop={s.hard_stop} />}
                    </p>
                    {/* Why a step waits or ended: a step whose files overlap a
                        sibling's starts again once that one merges. */}
                    {s.status_reason && STEP_REASON.has(s.status) && (
                      <p className="mt-0.5 text-xs text-[var(--color-muted-foreground)] [overflow-wrap:anywhere]">
                        {s.status_reason}
                      </p>
                    )}
                  </div>
                  <TaskStatusPill task={s} />
                </li>
              );
            })}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

function MarkdownCard({ title, text }: { title: string; text?: string | null }) {
  const t = useT();
  return (
    <Card>
      <CardHeader><CardTitle>{title}</CardTitle></CardHeader>
      <CardContent>
        {text
          ? <Markdown text={text} images="alt" baseLevel={3} className="max-w-prose" />
          : <p className="text-sm text-[var(--color-muted-foreground)]">{t("factory.complex.notWrittenYet")}</p>}
      </CardContent>
    </Card>
  );
}

const adrAnchor = (id: string) => `adr-${id}`;

/** A decision in full: context, options, the decision and its consequences. */
function AdrCard({ adr }: { adr: ComplexArtefact }) {
  const t = useT();
  return (
    <Card id={adrAnchor(adr.id)} tabIndex={-1} className="scroll-mt-20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]">
      <CardHeader>
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <CardTitle className="min-w-0 flex-1 basis-56 text-base">{adr.title}</CardTitle>
          <ArtefactMeta a={adr} />
        </div>
        {adr.summary && <p className="text-sm text-[var(--color-muted-foreground)]">{adr.summary}</p>}
      </CardHeader>
      <CardContent>
        {adr.body
          ? <Markdown text={adr.body} images="alt" baseLevel={4} className="max-w-prose" />
          : <p className="text-sm text-[var(--color-muted-foreground)]">{t("factory.complex.notWrittenYet")}</p>}
      </CardContent>
    </Card>
  );
}

const ARTEFACT_STATE_KEY: Record<string, string> = {
  proposed: "factory.artefact.state.proposed",
  accepted: "factory.artefact.state.accepted",
  rejected: "factory.artefact.state.rejected",
  superseded: "factory.artefact.state.superseded",
  merged: "factory.artefact.state.merged",
  open: "factory.artefact.state.open",
  resolved: "factory.artefact.state.resolved",
};

function ArtefactMeta({ a }: { a: ComplexArtefact }) {
  const t = useT();
  const state = a.state ? (ARTEFACT_STATE_KEY[a.state] ? t(ARTEFACT_STATE_KEY[a.state]) : a.state) : null;
  return (
    <span className="flex shrink-0 flex-wrap gap-x-2 text-xs text-[var(--color-muted-foreground)]">
      {state && <span className="font-medium text-[var(--color-foreground)]">{state}</span>}
      {a.source && <SourceLabel source={a.source} />}
      <span>{formatDateTime(a.updated_at)}</span>
    </span>
  );
}

/** Where an artefact came from, in the reader's language when its kind is
 *  known ("Review of PR #8"), a link when it has an http(s) one. */
function SourceLabel({ source }: { source: NonNullable<ComplexArtefact["source"]> }) {
  const t = useT();
  const key = source.kind ? SOURCE_KEY[source.kind] : undefined;
  const text = key ? t(key, { name: source.label }).trim() : source.label;
  const href = safeHref(source.href);
  return href
    ? <a href={href} target="_blank" rel="noreferrer" className="text-[var(--color-primary)] underline-offset-4 hover:underline">{text}</a>
    : <span>{text}</span>;
}

/** Why a complex task stopped and what a person does about it: each step
 *  that failed or was cancelled, with its reason and a way to run it again,
 *  and a money limit that refuses the next run. Drawn like a hard stop. */
function StoppedNote({ stopped, retryStep }: {
  stopped: NonNullable<ComplexTaskDetail["stopped"]>;
  retryStep?: (stepId: string) => React.ReactNode;
}) {
  const t = useT();
  // Over the money limit a retried step would stop again at its first run:
  // the limit is raised first.
  const retry = stopped.actions.includes("retry_step") && !stopped.over_cap ? retryStep : undefined;
  return (
    <div
      role="status"
      className="flex gap-3 rounded-xl border border-[var(--color-attention)]/40 bg-[var(--color-attention-soft)] p-4"
    >
      <OctagonAlertIcon aria-hidden className="mt-0.5 size-5 shrink-0 text-[var(--color-attention)]" />
      <div className="min-w-0 flex-1 space-y-3 text-sm [overflow-wrap:anywhere]">
        <p className="font-medium">{t("factory.hold.title")}</p>
        {stopped.steps.map((s, i) => (
          <div key={s.task_id} className="space-y-1">
            <p>
              <span className="font-medium">
                {t(s.status === "cancelled" ? "factory.stopped.stepCancelled" : "factory.stopped.stepFailed",
                  { n: s.index ?? i + 1 })}
              </span>{" "}
              <Link href={`/factory/${encodeURIComponent(s.task_id)}`} className="underline-offset-4 hover:underline">
                {s.title}
              </Link>
            </p>
            {s.stop && <p className="text-xs"><HardStopMark stop={s.stop} /></p>}
            {s.reason && <p className="text-xs text-[var(--color-muted-foreground)]">{s.reason}</p>}
            {retry && <div className="pt-1">{retry(s.task_id)}</div>}
            {stopped.over_cap && stopped.actions.includes("retry_step") && (
              <p className="text-xs">{t("factory.stopped.raiseFirst")}</p>
            )}
          </div>
        ))}
        {stopped.over_cap && (
          <div className="space-y-1">
            <p>
              <span className="font-medium">
                {t("factory.stopped.overCap", { spent: usd(stopped.spent_usd), cap: usd(stopped.cap_usd) })}
              </span>{" "}
              {t("factory.stopped.overCapWhy", { budget: usd(stopped.run_budget_usd) })}
            </p>
            {stopped.actions.includes("raise_cap") && (
              <p className="text-xs">
                {t("factory.stopped.raiseCap")}{" "}
                <Link href="/factory?settings=1" className="font-medium underline underline-offset-4">
                  {t("factory.stopped.openSettings")}
                </Link>
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

/** An artefact that is history: a resolved blocker, an ADR another one
 *  replaced or a person turned down. */
const ENDED = new Set(["resolved", "superseded", "rejected"]);
const ended = (a: ComplexArtefact) => !!a.state && ENDED.has(a.state);

const RAIL: { kind: ComplexArtefact["kind"]; title: string; empty: string }[] = [
  { kind: "adr", title: "factory.complex.railDecisions", empty: "factory.complex.railNoDecisions" },
  { kind: "blocker", title: "factory.complex.railBlockers", empty: "factory.complex.railNoBlockers" },
  { kind: "nuance", title: "factory.complex.railNuances", empty: "factory.complex.railNoNuances" },
  { kind: "doc", title: "factory.complex.railDocs", empty: "factory.complex.railNoDocs" },
];

function Rail({ artefacts, onOpenAdr }: { artefacts: ComplexArtefact[]; onOpenAdr: (id: string) => void }) {
  const t = useT();
  return (
    <DetailRail title={t("factory.complex.rail")}>
      {RAIL.map((r) => (
        <RailList
          key={r.kind}
          title={t(r.title)}
          empty={t(r.empty)}
          // Live lines first: a resolved blocker, a superseded or rejected
          // ADR is history.
          onOpen={r.kind === "adr" ? onOpenAdr : undefined}
          items={artefacts
            .filter((a) => a.kind === r.kind)
            .sort((a, b) => Number(ended(a)) - Number(ended(b)))}
        />
      ))}
    </DetailRail>
  );
}

function RailList({ title, empty, items, onOpen }: {
  title: string;
  empty: string;
  items: ComplexArtefact[];
  /** A line that opens in full elsewhere (an ADR in the Decisions tab). */
  onOpen?: (id: string) => void;
}) {
  const t = useT();
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, RAIL_LIMIT);
  // One person with one next step for every line (the ADRs of a spec that
  // waits): said once above the list, not on each line.
  const shared = sharedOwner(items);
  return (
    <DetailRailSection title={items.length > 0 ? `${title} · ${items.length}` : title}>
      {shared && <OwnerLine owner={shared} />}
      {items.length === 0 ? (
        <p className="text-xs text-[var(--color-muted-foreground)]">{empty}</p>
      ) : (
        <ul className="space-y-2.5">
          {shown.map((a) => (
            <li key={a.id} className="text-sm">
              {onOpen ? (
                <button
                  type="button"
                  onClick={() => onOpen(a.id)}
                  className={cn(
                    "rounded-sm text-left font-medium leading-snug hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]",
                    ended(a) && "text-[var(--color-muted-foreground)] line-through",
                  )}
                >
                  {a.title}
                </button>
              ) : (
                <p className={cn("font-medium leading-snug", ended(a) && "text-[var(--color-muted-foreground)] line-through")}>
                  {a.title}
                </p>
              )}
              {a.summary && <p className="mt-0.5 text-xs text-[var(--color-muted-foreground)]">{a.summary}</p>}
              {a.owner && !shared && <OwnerLine owner={a.owner} />}
              {a.source && <p className="mt-0.5 text-2xs text-[var(--color-muted-foreground)]"><SourceLabel source={a.source} /></p>}
            </li>
          ))}
        </ul>
      )}
      {items.length > RAIL_LIMIT && (
        <button
          type="button"
          onClick={() => setAll((v) => !v)}
          className="rounded-sm text-xs text-[var(--color-primary)] underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
        >
          {all ? t("factory.complex.showFewer") : t("factory.complex.showAll", { count: items.length })}
        </button>
      )}
    </DetailRailSection>
  );
}

/** The owner every line of a list shares, when there are two lines or more
 *  and all of them name the same person, step and link. */
function sharedOwner(items: ComplexArtefact[]): ComplexArtefact["owner"] | null {
  if (items.length < 2) return null;
  const key = (o: ComplexArtefact["owner"]) =>
    o ? JSON.stringify([o.kind, o.user_id ?? null, o.name ?? null, o.action ?? null, o.link ?? null]) : null;
  const first = key(items[0].owner);
  return first && items.every((a) => key(a.owner) === first) ? items[0].owner! : null;
}

/** "Next step: approve the plan · Kostiantyn", a link when it has one. */
function OwnerLine({ owner }: { owner: NonNullable<ComplexArtefact["owner"]> }) {
  const t = useT();
  const who = owner.name || t(owner.kind === "agent"
    ? "factory.complex.ownerAgent"
    : owner.kind === "system" ? "factory.complex.ownerSystem" : "factory.complex.ownerPerson");
  const here = useContext(Here);
  const href = owner.link && (owner.link.startsWith("/") || /^https?:\/\//i.test(owner.link)) ? owner.link : null;
  const self = !!here && !!href && href.split(/[?#]/)[0].replace(/\/$/, "") === here.href;
  const action = owner.action
    ? (self
      ? (
        <button
          type="button"
          onClick={here!.jump}
          className="rounded-sm text-left text-[var(--color-primary)] underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
        >
          {owner.action}
        </button>
      )
      : href
        ? <Link href={href} className="text-[var(--color-primary)] underline-offset-4 hover:underline">{owner.action}</Link>
        : owner.action)
    : null;
  return (
    <p className="mt-0.5 text-xs">
      {t("factory.complex.nextStepBy", { who })}
      {action && <>: {action}</>}
    </p>
  );
}

function EmptyCard({ text }: { text: string }) {
  return (
    <Card>
      <CardContent className="pt-5 sm:pt-6">
        <EmptyState title={text} />
      </CardContent>
    </Card>
  );
}
