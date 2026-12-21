"use client";

/**
 * One job in the side panel: every identifier the list leaves out (the raw
 * kind, the dedupe key, the job id, the workspace), the times, the full error
 * and the payload as formatted JSON. The actions live in the footer, for the
 * people allowed to use them.
 */

import { useEffect, useRef } from "react";
import { RotateCwIcon, SquareIcon, Trash2Icon } from "lucide-react";

import type { SyncJob } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { CodeBlock } from "@/components/ui/code-block";
import { KeyValueList, type KeyValueItem } from "@/components/ui/key-value";

import { canRetry, canStop, focusTargetAfter, formatWhen, panelActions, type PanelAction } from "./jobs-logic";

export type ScopedJob = SyncJob & { workspace_id?: string | null };

export function JobPanelBody({
  job,
  repository,
  showWorkspace,
  redacted,
  locale,
}: {
  job: ScopedJob;
  repository: string;
  /** Only a global admin sees more than one tenant's rows. */
  showWorkspace: boolean;
  /** A member: the API sent no payload and no error, and the dedupe key,
   *  built from the repository slug, is left out here as well. */
  redacted: boolean;
  /** The interface's language, for dates. */
  locale: string;
}) {
  const t = useT();
  const formatDateTime = (iso: string | null | undefined) => formatWhen(iso, locale);
  const hidden = <span className="text-[var(--color-muted-foreground)]">{t("admin.jobs.hiddenForRole")}</span>;

  const items: KeyValueItem[] = [
    { key: t("admin.jobs.field.kind"), value: job.kind, mono: true, copy: true },
    { key: t("admin.jobs.field.repository"), value: redacted ? hidden : repository },
    {
      key: t("admin.jobs.field.tries"),
      value: t("admin.jobs.triesValue", { attempts: job.attempts, max: job.max_attempts }),
    },
    { key: t("admin.jobs.field.created"), value: formatDateTime(job.created_at) },
  ];
  if (job.started_at) items.push({ key: t("admin.jobs.field.started"), value: formatDateTime(job.started_at) });
  if (job.finished_at) items.push({ key: t("admin.jobs.field.finished"), value: formatDateTime(job.finished_at) });
  if (job.status === "pending" || job.status === "deferred") {
    items.push({
      key: t(job.status === "deferred" ? "admin.jobs.field.nextCheck" : "admin.jobs.field.nextRun"),
      value: formatDateTime(job.next_run_at),
    });
  }
  if (job.status === "running" && job.locked_by) {
    items.push({ key: t("admin.jobs.field.lockedBy"), value: job.locked_by, mono: true });
  }
  if (job.enqueued_by) items.push({ key: t("admin.jobs.field.enqueuedBy"), value: job.enqueued_by });
  if (job.dedup_key && !redacted) items.push({ key: t("admin.jobs.field.dedupKey"), value: job.dedup_key, mono: true, copy: true });
  items.push({ key: t("admin.jobs.field.id"), value: job.id, mono: true, copy: true });
  if (showWorkspace) {
    items.push({
      key: t("admin.jobs.field.workspace"),
      value: job.workspace_id || t("admin.jobs.noWorkspace"),
      mono: Boolean(job.workspace_id),
      copy: job.workspace_id || undefined,
    });
  }

  const payload = JSON.stringify(job.payload ?? {}, null, 2);
  const failed = job.status === "failed" || job.status === "dead";
  // Long lines wrap inside the block, so its right padding is kept: a
  // scrolling <pre> drops the padding at the end of the scroll.
  const wrap = "[&_pre]:whitespace-pre-wrap [&_pre]:break-words";

  // A flex column, not space-y: the list's own `m-0` would cancel the
  // margin that space-y puts on it.
  return (
    <div className="flex flex-col gap-6">
      <KeyValueList items={items} />

      {job.status === "deferred" && (
        <section className="space-y-1 text-sm" data-testid="job-deferred">
          <h3 className="text-xs font-medium text-[var(--color-muted-foreground)]">{t("admin.jobs.waitingHeading")}</h3>
          <p>
            {t("admin.jobs.waitingForModel")}
            {job.defer_reason ? <> {job.defer_reason}.</> : null}{" "}
            {job.deferred_since ? t("admin.jobs.waitingSince", { time: formatDateTime(job.deferred_since) }) : ""}{" "}
            {t("admin.jobs.waitingChecks", { count: job.defer_checks ?? 0 })}
          </p>
        </section>
      )}

      {job.cancel_requested && job.status === "running" && (
        <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.jobs.stopRequested")}</p>
      )}

      {job.last_error && !redacted ? (
        <section className="space-y-2">
          <h3 className="text-xs font-medium text-[var(--color-muted-foreground)]">{t("admin.jobs.field.error")}</h3>
          <CodeBlock className={wrap} code={job.last_error.slice(0, 4000)} label={t("admin.jobs.field.error")} />
        </section>
      ) : redacted && failed ? (
        <section className="space-y-2">
          <h3 className="text-xs font-medium text-[var(--color-muted-foreground)]">{t("admin.jobs.field.error")}</h3>
          <p className="text-sm">{hidden}</p>
        </section>
      ) : null}

      <section className="space-y-2">
        <h3 className="text-xs font-medium text-[var(--color-muted-foreground)]">{t("admin.jobs.field.payload")}</h3>
        {redacted ? (
          <p className="text-sm">{hidden}</p>
        ) : (
          <CodeBlock className={wrap} code={payload} label={t("admin.jobs.field.payload")} />
        )}
      </section>
    </div>
  );
}

/** Stop, Retry and Remove for one job. Remove is the quiet one: it opens a
 *  confirmation, and it is never the loud button in the row.
 *
 *  Stop and Retry exist only in some states, so the button just pressed can
 *  disappear (and every button is disabled while a request runs). Focus is
 *  kept in the footer: after Stop or Retry, if focus is lost, it goes to the
 *  same action if it is still offered, else the next one, else Remove. The
 *  watch ends once the job's state has moved on. Removal is the page's: the
 *  panel closes and focus goes to the neighbouring row. */
export function JobPanelActions({
  job,
  onStop,
  onRetry,
  onRemove,
  busy,
}: {
  job: ScopedJob;
  onStop: () => void;
  onRetry: () => void;
  onRemove: () => void;
  busy: boolean;
}) {
  const t = useT();
  const boxRef = useRef<HTMLDivElement>(null);
  const pressed = useRef<{ action: PanelAction; state: string; id: string } | null>(null);

  const arm = (action: PanelAction) => {
    pressed.current = { action, state: job.status, id: job.id };
  };

  useEffect(() => {
    const p = pressed.current;
    const box = boxRef.current;
    if (!p || !box) return;
    if (p.id !== job.id) {
      pressed.current = null;
      return;
    }
    if (busy) return;
    // Only when focus was lost (the button went away or was disabled): a
    // person who has moved on elsewhere keeps their place.
    const active = document.activeElement as HTMLButtonElement | null;
    const lost = !active || active === document.body || !active.isConnected
      || (box.contains(active) && active.disabled);
    if (lost) {
      const target = focusTargetAfter(p.action, panelActions(job.status));
      box.querySelector<HTMLElement>(`[data-action="${target}"]`)?.focus({ preventScroll: true });
    }
    if (job.status !== p.state) pressed.current = null;
  }, [busy, job.id, job.status]);

  return (
    <div ref={boxRef} className="contents">
      <Button data-action="remove" variant="ghost" size="sm" className="mr-auto" onClick={onRemove} disabled={busy}>
        <Trash2Icon aria-hidden />
        {t("admin.jobs.remove")}
      </Button>
      {canStop(job.status) && (
        <Button
          data-action="stop"
          variant="outline"
          size="sm"
          onClick={() => { arm("stop"); onStop(); }}
          disabled={busy}
          title={t(job.status === "deferred" ? "admin.jobs.cancelDeferredTitle" : "admin.jobs.cancelTitle")}
        >
          <SquareIcon aria-hidden />
          {t("admin.jobs.cancel")}
        </Button>
      )}
      {canRetry(job.status) && (
        <Button data-action="retry" variant="outline" size="sm" onClick={() => { arm("retry"); onRetry(); }} disabled={busy}>
          <RotateCwIcon aria-hidden />
          {t("admin.jobs.retry")}
        </Button>
      )}
    </div>
  );
}
