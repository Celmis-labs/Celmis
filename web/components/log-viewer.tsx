"use client";

/**
 * LogViewer: lines of a log or a stream, in the mono face on a sunken well.
 *
 *   each line   time (in the interface language), the level as a WORD, the
 *               source, the message; a traceback sits under its line
 *   following   new lines scroll into view only while the person is at the
 *               end. Scrolling up stops it; "Jump to latest" (or scrolling
 *               back down) starts it again
 *   long lines  wrap, or (`wrap` off) scroll sideways inside the viewer, never
 *               the page
 *
 * It is its own scroll box and fills the height its parent gives it, so it
 * is not put inside a card. The toolbar (level, filter, Pause, Copy) belongs
 * to the page, which also decides what is in `lines`.
 */

import * as React from "react";
import { ArrowDownIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { followAfterScroll, formatClock, levelTone, type LevelTone, type LogLine } from "@/components/log-viewer-logic";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export type { LogLine } from "@/components/log-viewer-logic";

const TONE: Record<LevelTone, string> = {
  severe: "font-semibold text-[var(--color-sev-error)]",
  warning: "font-semibold text-[var(--color-sev-warning)]",
  quiet: "text-[var(--color-muted-foreground)]",
};

const LogRow = React.memo(function LogRow({
  line, locale, wrap,
}: { line: LogLine; locale: string; wrap: boolean }) {
  return (
    <div className="border-b border-[var(--color-border)]/50 px-3 py-1 last:border-b-0">
      <div className={cn("flex gap-x-3", wrap ? "flex-wrap sm:flex-nowrap" : "w-max min-w-full")}>
        <span className="shrink-0 tabular-nums text-[var(--color-muted-foreground)]">
          {formatClock(line.ts, locale)}
        </span>
        <span className={cn("w-[5.5rem] shrink-0", TONE[levelTone(line.level)])}>{line.level}</span>
        <span
          className={cn(
            "shrink-0 text-[var(--color-muted-foreground)]",
            wrap && "max-w-full break-all sm:max-w-[16rem] sm:truncate",
          )}
          title={line.source}
        >
          {line.source}
        </span>
        <span className={cn("min-w-0 flex-1", wrap ? "whitespace-pre-wrap break-words" : "whitespace-pre")}>
          {line.message}
        </span>
      </div>
      {line.detail && (
        <pre
          className={cn(
            "mt-1 text-[var(--color-sev-error)]",
            wrap ? "whitespace-pre-wrap break-words" : "whitespace-pre",
          )}
        >
          {line.detail}
        </pre>
      )}
    </div>
  );
});

export function LogViewer({
  lines,
  emptyText,
  jumpLabel,
  label,
  wrap = true,
  className,
}: {
  lines: readonly LogLine[];
  /** Shown when there are no lines ("No lines match"). */
  emptyText: string;
  /** The "Jump to latest" button. */
  jumpLabel: string;
  /** Names the region for assistive technology. */
  label: string;
  wrap?: boolean;
  className?: string;
}) {
  const { locale } = useI18n();
  const box = React.useRef<HTMLDivElement>(null);
  const [following, setFollowing] = React.useState(true);

  // Lines changed: stay on the newest one, but only if that is where the
  // person was. Reads and writes the element in the effect, not in render.
  React.useLayoutEffect(() => {
    const el = box.current;
    if (el && following) el.scrollTop = el.scrollHeight;
  }, [lines, wrap, following]);

  const onScroll = () => {
    const el = box.current;
    if (!el) return;
    const next = followAfterScroll(el);
    setFollowing((cur) => (cur === next ? cur : next));
  };

  const jump = () => {
    const el = box.current;
    if (el) el.scrollTop = el.scrollHeight;
    setFollowing(true);
  };

  return (
    <div className={cn("relative min-h-0 min-w-0", className)}>
      <div
        ref={box}
        role="log"
        aria-label={label}
        aria-live="off"
        tabIndex={0}
        onScroll={onScroll}
        className="h-full overflow-auto rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)] font-mono text-xs leading-[18px] text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
      >
        {lines.length === 0 ? (
          <p className="px-3 py-6 text-center font-sans text-sm text-[var(--color-muted-foreground)]">{emptyText}</p>
        ) : (
          lines.map((l) => <LogRow key={l.id} line={l} locale={locale} wrap={wrap} />)
        )}
      </div>
      {!following && lines.length > 0 && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={jump}
          className="absolute bottom-3 right-5 shadow-[var(--shadow-md)]"
        >
          <ArrowDownIcon aria-hidden className="size-4" />
          {jumpLabel}
        </Button>
      )}
    </div>
  );
}
