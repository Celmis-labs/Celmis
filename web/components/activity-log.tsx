"use client";

/**
 * ActivityLog: what an agent did and said, as a calm list a person can read
 * while it is still being written.
 *
 *   entries      typed: you, agent (markdown), tool call, note, error
 *   tool calls   one collapsed row each (name and the first line of the
 *                input); open it for the whole input and the result. A run of
 *                four or more folds under one line; a run holding a failure
 *                stays open
 *   time         the moment the browser received an entry, in the interface
 *                language; entries replayed from the stored log have none
 *   scrolling    the log follows the end only while the reader is within 80px
 *                of it. Scrolled up, it stays where it is and a "Jump to
 *                latest" button says how much has arrived. Nothing is forced.
 *   states       loading (skeleton), error (ErrorState with Retry), empty
 *   status       `statusLine` ("Connecting", "Reconnecting, attempt 2",
 *                "Ended") sits OUTSIDE the live region, so a screen reader
 *                hears new entries, not every change of the connection
 *   long logs    the last 400 entries are drawn; "Show earlier" reveals more
 *
 * Every string comes in through `labels` and the language through `locale`,
 * so the component has no message keys of its own and a page of any module
 * (a session, later a task's log) can use it. Text is 13px at the smallest on
 * every screen size.
 */

import * as React from "react";
import { ArrowDownIcon, ChevronRightIcon } from "lucide-react";

import { Markdown } from "@/components/markdown";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusPill } from "@/components/ui/status";
import { cn } from "@/lib/utils";
import {
  FOLD_AT, WINDOW, firstLine, formatEntryTime, groupEntries, isNearEnd, toolNames, toolRunOpen, windowStart,
  type ActivityBlock, type ActivityEntry, type ToolEntry,
} from "@/components/activity-log-logic";

export type { ActivityEntry, ToolEntry } from "@/components/activity-log-logic";

export type ActivityLabels = {
  /** Names the scrollable log region. */
  region: string;
  you: string;
  agent: string;
  input: string;
  result: string;
  /** The word on a tool call that failed. */
  failed: string;
  jumpToLatest: string;
  /** "Jump to latest (3 new)" */
  jumpToLatestNew: (count: number) => string;
  /** "Show 120 earlier entries" */
  showEarlier: (count: number) => string;
  /** "7 tool calls: Read, Edit" */
  toolRun: (count: number, names: string) => string;
  /** The log is empty and nothing is coming. */
  empty: string;
  /** Shown while the first entries are awaited. */
  waiting: string;
};

const INDENT = "sm:grid sm:grid-cols-[5.5rem_minmax(0,1fr)] sm:gap-x-4";

export function ActivityLog({
  entries,
  labels,
  locale,
  loading = false,
  error,
  onRetry,
  retrying = false,
  statusLine,
  className,
  scrollClassName,
}: {
  entries: readonly ActivityEntry[];
  labels: ActivityLabels;
  /** The interface language code, for the times. */
  locale: string;
  /** Nothing has arrived yet and something is expected. */
  loading?: boolean;
  /** The log could not be read. */
  error?: unknown;
  onRetry?: () => void;
  retrying?: boolean;
  /** One line about the connection, drawn above the log, outside its live region. */
  statusLine?: React.ReactNode;
  className?: string;
  /** Height limits of the scrolling area. */
  scrollClassName?: string;
}) {
  const scroller = React.useRef<HTMLDivElement>(null);
  // Read by the effect that follows the end; kept in a ref so a scroll event
  // does not re-render a long log.
  const atEnd = React.useRef(true);
  const [away, setAway] = React.useState(false);
  const [seen, setSeen] = React.useState(0);
  const [limit, setLimit] = React.useState(WINDOW);
  const [runChoice, setRunChoice] = React.useState<Record<string, boolean>>({});
  const [openTools, setOpenTools] = React.useState<ReadonlySet<string>>(() => new Set());

  const onScroll = () => {
    const el = scroller.current;
    if (!el) return;
    const near = isNearEnd(el);
    atEnd.current = near;
    setAway((was) => (was === !near ? was : !near));
  };

  // Follow the end only when the reader is at it. Otherwise leave them where
  // they are: every frame would yank them off what they scrolled back to read.
  React.useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    if (atEnd.current) {
      el.scrollTop = el.scrollHeight;
      setSeen(entries.length);
    }
  }, [entries.length]);

  const jump = () => {
    const el = scroller.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    atEnd.current = true;
    setAway(false);
    setSeen(entries.length);
    el.focus({ preventScroll: true });
  };

  const toggleTool = React.useCallback((id: string) => {
    setOpenTools((cur) => {
      const next = new Set(cur);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const start = windowStart(entries.length, limit);
  const blocks = React.useMemo(() => groupEntries(entries.slice(start)), [entries, start]);
  const clock = React.useCallback((at?: number) => formatEntryTime(at, locale), [locale]);
  const newCount = Math.max(0, entries.length - seen);

  let body: React.ReactNode;
  if (error) {
    body = <ErrorState error={error} onRetry={onRetry} retrying={retrying} />;
  } else if (entries.length === 0 && loading) {
    body = (
      <div className="space-y-4 p-4" aria-busy="true">
        <span className="sr-only">{labels.waiting}</span>
        <Skeleton className="h-4 w-1/3" />
        <Skeleton className="h-4 w-4/5" />
        <Skeleton className="h-4 w-3/5" />
      </div>
    );
  } else if (entries.length === 0) {
    body = <EmptyState variant="compact" title={labels.empty} />;
  } else {
    body = (
      <div className="space-y-3 p-4 sm:p-5">
        {start > 0 && (
          <div className="flex justify-center">
            <Button type="button" variant="ghost" size="sm" onClick={() => setLimit((n) => n + WINDOW)}>
              {labels.showEarlier(start)}
            </Button>
          </div>
        )}
        {blocks.map((block, i) =>
          block.type === "tools" ? (
            <ToolRun
              key={block.id}
              block={block}
              isLast={i === blocks.length - 1}
              choice={runChoice[block.id]}
              onChoose={(open) => setRunChoice((c) => ({ ...c, [block.id]: open }))}
              openTools={openTools}
              onToggleTool={toggleTool}
              labels={labels}
              clock={clock}
            />
          ) : (
            <EntryRow key={block.id} entry={block.entry} separated={block.separated} labels={labels} time={clock(block.entry.at)} />
          ),
        )}
      </div>
    );
  }

  return (
    <div className={cn("flex min-h-0 flex-col gap-2", className)}>
      {statusLine && (
        <div role="status" className="min-h-5 text-dense text-[var(--color-muted-foreground)]">
          {statusLine}
        </div>
      )}
      <div className="relative min-h-0">
        <div
          ref={scroller}
          onScroll={onScroll}
          role="log"
          aria-label={labels.region}
          aria-live="polite"
          aria-relevant="additions"
          tabIndex={0}
          className={cn(
            "overflow-y-auto overscroll-contain rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]",
            scrollClassName,
          )}
        >
          {body}
        </div>
        {away && !error && entries.length > 0 && (
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={jump}
            className="absolute bottom-3 left-1/2 -translate-x-1/2 shadow-[var(--shadow-md)]"
          >
            <ArrowDownIcon aria-hidden />
            {newCount > 0 ? labels.jumpToLatestNew(newCount) : labels.jumpToLatest}
          </Button>
        )}
      </div>
    </div>
  );
}

// ─── rows ────────────────────────────────────────────────────────────────

/** The two lines at the left of a row: who, and when. */
function Margin({ label, time }: { label?: string; time: string }) {
  if (!label && !time) return <div className="hidden sm:block" />;
  return (
    <div className="flex items-baseline gap-2 text-dense sm:flex-col sm:gap-0.5 sm:pt-0.5">
      {label && <span className="font-medium text-[var(--color-foreground)]">{label}</span>}
      {time && <time className="tabular-nums text-[var(--color-muted-foreground)]">{time}</time>}
    </div>
  );
}

/** Memoised: every frame of the stream renders the list again, and without it
 *  each frame would parse every earlier answer. */
const AgentText = React.memo(function AgentText({ text }: { text: string }) {
  return <Markdown text={text} className="wrap-anywhere text-sm" />;
});

const EntryRow = React.memo(function EntryRow({
  entry, separated, labels, time,
}: {
  entry: Exclude<ActivityEntry, ToolEntry>;
  separated: boolean;
  labels: ActivityLabels;
  time: string;
}) {
  const label = entry.kind === "user" ? labels.you : entry.kind === "agent" ? labels.agent : undefined;
  return (
    <div
      className={cn(
        "flex flex-col gap-1",
        INDENT,
        separated && "mt-5 border-t border-[var(--color-border)] pt-5",
      )}
    >
      <Margin label={label} time={time} />
      <div className="min-w-0">
        {entry.kind === "user" ? (
          <div className="whitespace-pre-wrap wrap-anywhere rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)] px-3 py-2 text-sm">
            {entry.text}
          </div>
        ) : entry.kind === "agent" ? (
          <AgentText text={entry.text} />
        ) : entry.kind === "error" ? (
          <Callout tone="danger" className="text-dense wrap-anywhere">{entry.text}</Callout>
        ) : (
          <p className="text-dense wrap-anywhere text-[var(--color-muted-foreground)]">{entry.text}</p>
        )}
      </div>
    </div>
  );
});

function ToolRun({
  block, isLast, choice, onChoose, openTools, onToggleTool, labels, clock,
}: {
  block: Extract<ActivityBlock, { type: "tools" }>;
  isLast: boolean;
  choice: boolean | undefined;
  onChoose: (open: boolean) => void;
  openTools: ReadonlySet<string>;
  onToggleTool: (id: string) => void;
  labels: ActivityLabels;
  clock: (at?: number) => string;
}) {
  const { tools } = block;
  const open = toolRunOpen(tools, isLast, choice);
  const folds = tools.length >= FOLD_AT;
  const listId = React.useId();

  return (
    <div className={cn("flex flex-col gap-1", INDENT)}>
      <Margin time={clock(tools[0].at)} />
      <div className="min-w-0">
        {folds && (
          <button
            type="button"
            aria-expanded={open}
            aria-controls={listId}
            onClick={() => onChoose(!open)}
            className="flex min-h-11 w-full items-center gap-2 rounded-md px-2 text-left text-dense text-[var(--color-muted-foreground)] hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:min-h-9"
          >
            <ChevronRightIcon aria-hidden className={cn("size-4 shrink-0 transition-transform", open && "rotate-90")} />
            <span className="min-w-0 truncate">{labels.toolRun(tools.length, toolNames(tools))}</span>
            {!open && tools.some((t) => t.failed) && (
              <StatusPill status="failed" label={labels.failed} icon className="text-dense" />
            )}
          </button>
        )}
        <ul
          id={listId}
          hidden={folds && !open}
          className={cn("m-0 list-none space-y-0.5 p-0", folds && "border-l border-[var(--color-border)] pl-2")}
        >
          {tools.map((tool) => (
            <ToolRow
              key={tool.id}
              tool={tool}
              open={openTools.has(tool.id)}
              onToggle={onToggleTool}
              labels={labels}
            />
          ))}
        </ul>
      </div>
    </div>
  );
}

const ToolRow = React.memo(function ToolRow({
  tool, open, onToggle, labels,
}: {
  tool: ToolEntry;
  open: boolean;
  onToggle: (id: string) => void;
  labels: ActivityLabels;
}) {
  const panel = React.useId();
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => onToggle(tool.id)}
        className="flex min-h-11 w-full items-center gap-2 rounded-md px-2 text-left text-dense hover:bg-[var(--color-accent)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:min-h-9"
      >
        <ChevronRightIcon
          aria-hidden
          className={cn("size-4 shrink-0 text-[var(--color-muted-foreground)] transition-transform", open && "rotate-90")}
        />
        <span className="shrink-0 font-mono font-medium">{tool.name}</span>
        <span className="min-w-0 flex-1 truncate font-mono text-[var(--color-muted-foreground)]">
          {firstLine(tool.input)}
        </span>
        {tool.failed && <StatusPill status="failed" label={labels.failed} icon className="text-dense" />}
      </button>
      <div id={panel} hidden={!open} className="space-y-3 pb-2 pl-8 pr-2 pt-1">
        <Payload title={labels.input} text={tool.input} />
        {tool.result !== undefined && <Payload title={labels.result} text={tool.result} />}
      </div>
    </li>
  );
});

function Payload({ title, text }: { title: string; text: string }) {
  return (
    <div className="space-y-1">
      <div className="text-dense font-medium text-[var(--color-muted-foreground)]">{title}</div>
      <pre className="m-0 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-md border border-[var(--color-border)] bg-[var(--color-muted)] p-3 font-mono text-dense text-[var(--color-foreground)]">
        {text || "—"}
      </pre>
    </div>
  );
}
