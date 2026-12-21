"use client";

/**
 * The run's findings: a table of severity, category, title and file, and the
 * finding you pick opened beside it — in full, with the lines it points at
 * from the diff and the actions that belong to it. On a narrow screen the same
 * card opens in a dialog instead of beside the table.
 *
 * The drift report (a deterministic grep, not a model's judgement) stays above
 * and apart from the findings: two different kinds of claim must not share a
 * list.
 */

import { useEffect, useRef, useState } from "react";
import { XIcon } from "lucide-react";

import type { FindingOut, FindingsPayload } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { DiffMark } from "@/components/diff-viewer";
import { DiffViewer } from "@/components/diff-viewer";
import { DriftPanel } from "@/components/drift-panel";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { SkeletonRows } from "@/components/ui/skeleton";
import { SeverityBadge, toSeverity } from "@/components/ui/status";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { ErrorState } from "./error-state";
import { FindingCard, type FeedbackState } from "./finding-card";
import { findingKey, restoreFocus } from "./run-helpers";
import { useMediaQuery } from "./use-media-query";

export type DiffState = {
  diff: string | null;
  available: boolean;
  loading: boolean;
  error: string | null;
  retry: () => void;
};

/** The marks the diff draws: one per finding, at its line of the new file. */
export function marksOf(
  findings: FindingOut[], sevWord: (s: string) => string,
): DiffMark[] {
  return findings.map((f) => ({
    id: f.id,
    file: f.file_path,
    line: f.line,
    severity: toSeverity(f.severity),
    label: `${sevWord(f.severity)}: ${f.title}`,
  }));
}

export function FindingsTab({
  runId, payload, loading, error, onRetry, loadMore, selectedId, onSelect,
  feedback, diff, onViewInChanges,
}: {
  runId: string;
  payload: FindingsPayload | undefined;
  loading: boolean;
  error: unknown;
  onRetry: () => void;
  loadMore: () => void;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  feedback: Map<string, FeedbackState>;
  diff: DiffState;
  onViewInChanges: (f: FindingOut) => void;
}) {
  const { t } = useI18n();
  const wide = useMediaQuery("(min-width: 1024px)");
  // The row that opened the sheet; focus goes back to it when the sheet closes.
  const [opener, setOpener] = useState<HTMLElement | null>(null);
  const select = (id: string | null, from?: HTMLElement | null) => {
    if (id && from) setOpener(from);
    onSelect(id);
  };
  // A finding opened from a mark in Changes arrives with the focus nowhere
  // (the mark went away with its tab): put it on the panel that opened.
  const panelRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!selectedId) return;
    const a = document.activeElement;
    if (!a || a === document.body) panelRef.current?.focus();
  }, [selectedId]);
  const closePanel = () => {
    onSelect(null);
    if (opener?.isConnected) opener.focus();
  };
  if (loading) return <SkeletonRows rows={4} />;
  if (error) return <ErrorState title={t("reviews.run.findingsFailed")} error={error} onRetry={onRetry} />;
  const p = payload;
  if (!p) return null;
  if (p.legacy) {
    // The re-run lived here once — buried two clicks deep in the one panel a
    // legacy run happens to open. Every row carries the (admin-gated) re-run
    // now, so this is just the notice.
    return (
      <p className="text-sm text-[var(--color-muted-foreground)]">{t("reviews.legacyFindings")}</p>
    );
  }
  if (!p.findings.length) {
    // Drift stands on its own. A review that produced no model findings can
    // still have caught a constant left behind in a sibling repository, and
    // rendering "no findings" over it would hide the one result that needed
    // no interpretation.
    return (
      <div className="space-y-3">
        <DriftPanel drift={p.drift} />
        {!p.drift?.hits.length && (
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("reviews.noFindings")}</p>
        )}
      </div>
    );
  }

  const selected = p.findings.find((f) => f.id === selectedId) ?? null;
  const card = selected && (
    <FindingCard
      f={selected}
      runId={runId}
      pr={p.pr}
      feedback={feedback.get(findingKey(selected)) ?? null}
      onViewInChanges={() => onViewInChanges(selected)}
    >
      <div>
        <div className="mb-1 text-xs font-medium text-[var(--color-muted-foreground)]">
          {t("reviews.run.atItsLine")}
        </div>
        <DiffViewer
          diff={diff.diff}
          available={diff.available}
          loading={diff.loading}
          error={diff.error}
          onRetry={diff.retry}
          excerpt={{ path: selected.file_path, line: selected.line, context: 4 }}
        />
      </div>
    </FindingCard>
  );

  return (
    <div className={cn("grid gap-4", selected && wide && "lg:grid-cols-[minmax(0,1fr)_28rem]")}>
      <div className="min-w-0 space-y-3">
        {/* ABOVE the model's findings and outside their list. Not styling: a
            grep result and a judgement are different kinds of claim, and one
            list behind a badge invites equal trust in both. */}
        <DriftPanel drift={p.drift} />
        <FindingsTable findings={p.findings} selectedId={selectedId} onSelect={select} />
        <div className="flex flex-wrap items-center gap-3 text-xs text-[var(--color-muted-foreground)]">
          <span>{t("reviews.findingsCount", { shown: p.findings.length, total: p.total })}</span>
          {p.findings.length < p.total && (
            <Button type="button" size="xs" variant="outline" onClick={loadMore}>
              {t("reviews.loadMore", { count: p.total - p.findings.length })}
            </Button>
          )}
        </div>
      </div>
      {selected && wide && (
        // Sticky below the app's sticky top bar (2.75rem), not under it, and
        // never taller than the space left, so no part of it is out of reach.
        <aside
          ref={panelRef}
          tabIndex={-1}
          aria-label={selected.title}
          onKeyDown={(e) => { if (e.key === "Escape" && !e.defaultPrevented) closePanel(); }}
          className="min-w-0 self-start rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-4 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] lg:sticky lg:top-[calc(2.75rem_+_env(safe-area-inset-top)_+_1rem)] lg:max-h-[calc(100dvh_-_2.75rem_-_env(safe-area-inset-top)_-_2rem)] lg:overflow-y-auto"
        >
          <div className="mb-2 flex justify-end">
            <Button type="button" variant="ghost" size="icon-sm" onClick={closePanel}
              aria-label={t("reviews.run.closePanel")}>
              <XIcon aria-hidden />
            </Button>
          </div>
          {card}
        </aside>
      )}
      {selected && !wide && (
        <Dialog open onOpenChange={(o) => { if (!o) onSelect(null); }}>
          <DialogContent className="max-w-2xl" onCloseAutoFocus={restoreFocus(opener)}>
            <DialogTitle className="sr-only">{selected.title}</DialogTitle>
            <DialogDescription className="sr-only">{`${selected.file_path}:${selected.line}`}</DialogDescription>
            {card}
          </DialogContent>
        </Dialog>
      )}
    </div>
  );
}

function FindingsTable({
  findings, selectedId, onSelect,
}: {
  findings: FindingOut[];
  selectedId: string | null;
  onSelect: (id: string | null, from?: HTMLElement | null) => void;
}) {
  const { t } = useI18n();
  const word = (s: string) => t(`reviews.sev.${toSeverity(s)}`);
  return (
    <>
      <div className="hidden overflow-hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] md:block">
        <Table>
          <THead>
            <TR>
              <TH className="whitespace-nowrap">{t("reviews.run.colSeverity")}</TH>
              <TH className="whitespace-nowrap">{t("reviews.run.colCategory")}</TH>
              <TH className="w-full">{t("reviews.run.colTitle")}</TH>
              <TH>{t("reviews.run.colFile")}</TH>
            </TR>
          </THead>
          <TBody>
            {findings.map((f) => {
              const on = f.id === selectedId;
              return (
                <TR key={f.id} onClick={(e) => onSelect(on ? null : f.id, e.currentTarget.querySelector("button"))}
                  className={cn("cursor-pointer", on && "bg-[var(--color-selected)] hover:bg-[var(--color-selected)]")}>
                  <TD className="whitespace-nowrap">
                    <SeverityBadge severity={toSeverity(f.severity)} label={word(f.severity)} />
                  </TD>
                  <TD className="whitespace-nowrap text-[var(--color-muted-foreground)]">{f.agent}</TD>
                  <TD className="max-w-0">
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={(e) => { e.stopPropagation(); onSelect(on ? null : f.id, e.currentTarget); }}
                      aria-pressed={on}
                      className="block h-auto w-full justify-start truncate px-0 text-left font-medium text-[var(--color-foreground)] hover:bg-transparent sm:h-auto"
                    >
                      {f.title}
                    </Button>
                  </TD>
                  <TD className="whitespace-nowrap font-mono text-xs text-[var(--color-muted-foreground)]">
                    <span className="block max-w-72 truncate" title={`${f.file_path}:${f.line}`}>
                      {f.file_path}:{f.line}
                    </span>
                  </TD>
                </TR>
              );
            })}
          </TBody>
        </Table>
      </div>
      <ul className="divide-y divide-[var(--color-border)] overflow-hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] md:hidden">
        {findings.map((f) => (
          <li key={f.id}>
            <Button
              type="button"
              variant="ghost"
              onClick={(e) => onSelect(f.id === selectedId ? null : f.id, e.currentTarget)}
              aria-pressed={f.id === selectedId}
              className="flex h-auto w-full flex-col items-stretch justify-start gap-1.5 whitespace-normal rounded-none px-3 py-3 text-left font-normal text-[var(--color-foreground)] sm:h-auto"
            >
              <span className="text-dense font-medium wrap-anywhere">{f.title}</span>
              <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[var(--color-muted-foreground)]">
                <SeverityBadge severity={toSeverity(f.severity)} label={word(f.severity)} />
                <span>{f.agent}</span>
                <span className="min-w-0 truncate font-mono">{f.file_path}:{f.line}</span>
              </span>
            </Button>
          </li>
        ))}
      </ul>
    </>
  );
}
