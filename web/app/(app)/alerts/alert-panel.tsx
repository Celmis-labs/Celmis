"use client";

/**
 * One alert as monitoring sent it, beside the list: its title, body and
 * facts, and the three things a person on call does with it. "Fix from here"
 * is the panel's one primary action and hands the alert to a new session.
 * On a phone the panel is a full-screen sheet with the actions at the bottom
 * (SidePanel does both).
 */

import Link from "next/link";
import { BotIcon, CheckIcon } from "lucide-react";

import type { IncomingAlert } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { Button, buttonVariants } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { KeyValueList, type KeyValueItem } from "@/components/ui/key-value";
import { SidePanel, type SidePanelState } from "@/components/ui/side-panel";
import { SeverityBadge, StatusPill } from "@/components/ui/status";

import { STATE_PILL, alertSeverity, fixFromHereHref, formatWhen } from "./alerts-logic";

export const STATE_LABEL_KEY: Record<IncomingAlert["status"], string> = {
  new: "alerts.state.new",
  acked: "alerts.state.acked",
  fixed: "alerts.state.fixed",
};

export const SEVERITY_LABEL_KEY: Record<IncomingAlert["severity"], string> = {
  critical: "alerts.severity.critical",
  error: "alerts.severity.error",
  warning: "alerts.severity.warning",
  info: "alerts.severity.info",
};

export function AlertStatePill({ status }: { status: IncomingAlert["status"] }) {
  const t = useT();
  return <StatusPill status={STATE_PILL[status]} label={t(STATE_LABEL_KEY[status])} icon />;
}

export function AlertSeverityBadge({ severity }: { severity: string }) {
  const t = useT();
  const sev = alertSeverity(severity);
  return <SeverityBadge severity={sev} label={t(SEVERITY_LABEL_KEY[sev])} />;
}

export function AlertPanel({
  alert,
  open,
  state,
  error,
  onRetry,
  onClose,
  onPrevious,
  onNext,
  onSetStatus,
  pendingStatus,
}: {
  alert: IncomingAlert | undefined;
  open: boolean;
  state: SidePanelState;
  error?: unknown;
  onRetry?: () => void;
  onClose: () => void;
  onPrevious?: () => void;
  onNext?: () => void;
  onSetStatus: (a: IncomingAlert, status: "acked" | "fixed") => void;
  /** The status being written to this alert right now, if any. */
  pendingStatus?: string | null;
}) {
  const { t, locale } = useI18n();

  const facts: KeyValueItem[] = alert
    ? [
        { key: t("alerts.col.severity"), value: <AlertSeverityBadge severity={alert.severity} /> },
        { key: t("alerts.col.state"), value: <AlertStatePill status={alert.status} /> },
        { key: t("alerts.col.repo"), value: alert.repo_hint ?? t("alerts.noRepo"), mono: !!alert.repo_hint },
        { key: t("alerts.panel.source"), value: alert.source },
        { key: t("alerts.col.received"), value: formatWhen(alert.created_at, locale) },
        ...(alert.session_id
          ? [{
              key: t("alerts.panel.session"),
              value: (
                <Link href={`/claude/${alert.session_id}`} className="underline underline-offset-2 hover:text-[var(--color-foreground)]">
                  {t("alerts.panel.openSession")}
                </Link>
              ),
            }]
          : []),
        { key: t("alerts.panel.id"), value: alert.id, mono: true, copy: true as const },
      ]
    : [];

  const footer = alert && alert.status !== "fixed" ? (
    <>
      <Button
        variant="outline"
        size="sm"
        loading={pendingStatus === "fixed"}
        disabled={!!pendingStatus}
        onClick={() => onSetStatus(alert, "fixed")}
      >
        <CheckIcon aria-hidden /> {t("alerts.markFixed")}
      </Button>
      {alert.status === "new" && (
        <Button
          variant="outline"
          size="sm"
          loading={pendingStatus === "acked"}
          disabled={!!pendingStatus}
          onClick={() => onSetStatus(alert, "acked")}
        >
          {t("alerts.ack")}
        </Button>
      )}
      <Link href={fixFromHereHref(alert)} className={buttonVariants({ size: "sm" })}>
        <BotIcon aria-hidden /> {t("alerts.fixFromHere")}
      </Link>
    </>
  ) : undefined;

  return (
    <SidePanel
      open={open}
      onClose={onClose}
      // The panel's heading is one line and cuts a long title off; the hover
      // text and the first line of the body carry it whole.
      title={alert ? <span title={alert.title}>{alert.title}</span> : t("alerts.panel.title")}
      status={alert ? <AlertStatePill status={alert.status} /> : undefined}
      state={state}
      errorContent={<ErrorState error={error} onRetry={onRetry} />}
      notFoundContent={<EmptyState variant="compact" title={t("alerts.panel.notFound")} />}
      onPrevious={onPrevious}
      onNext={onNext}
      footer={footer}
    >
      {alert && (
        // A flex column, not space-y: KeyValueList's own `m-0` cancels the
        // margin space-y would put on the line after it.
        <div className="flex flex-col gap-4">
          <p className="break-words text-base font-semibold leading-snug text-[var(--color-foreground)]">{alert.title}</p>
          <section className="space-y-1.5">
            <h3 className="text-xs font-medium text-[var(--color-muted-foreground)]">{t("alerts.panel.body")}</h3>
            {alert.body ? (
              <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-[var(--color-muted)] p-3 font-mono text-xs leading-relaxed text-[var(--color-foreground)] ring-1 ring-inset ring-[var(--color-border)]">
                {alert.body}
              </pre>
            ) : (
              <p className="text-sm text-[var(--color-muted-foreground)]">{t("alerts.panel.noBody")}</p>
            )}
          </section>
          <KeyValueList items={facts} />
          {alert.status === "fixed" && (
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("alerts.panel.fixedNote")}</p>
          )}
        </div>
      )}
    </SidePanel>
  );
}
