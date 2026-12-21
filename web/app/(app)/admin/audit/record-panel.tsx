"use client";

/**
 * The side panel of one audit record: every field the record carries, the
 * redaction counts, and the hashes the log keeps instead of the prompt and
 * the response. Fields the record does not have are left out, not drawn as
 * dashes.
 */

import * as React from "react";

import { KeyValueList, type KeyValueItem } from "@/components/ui/key-value";
import { SidePanel } from "@/components/ui/side-panel";
import { StatusPill } from "@/components/ui/status";
import { useI18n } from "@/lib/i18n";

import { dictEntries, formatDuration, type FullAuditRecord } from "./audit-logic";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">{title}</h3>
      {children}
    </section>
  );
}

export function RecordPanel({
  record,
  showWorkspace,
  onClose,
  onPrevious,
  onNext,
}: {
  record: FullAuditRecord | null;
  /** Only a global administrator reads records of more than one workspace. */
  showWorkspace: boolean;
  onClose: () => void;
  onPrevious?: () => void;
  onNext?: () => void;
}) {
  const { t, locale } = useI18n();
  if (!record) return null;
  const r = record;

  const has = (v: unknown) => v !== undefined && v !== null && v !== "";
  const item = (key: string, value: unknown, opts: Omit<KeyValueItem, "key" | "value"> = {}): KeyValueItem[] =>
    has(value) ? [{ key, value: String(value), ...opts }] : [];

  const what: KeyValueItem[] = [
    ...item(t("admin.audit.colTime"), r.timestamp, { mono: true }),
    ...item(t("admin.audit.colOperation"), r.operation, { mono: true }),
    ...item(t("admin.audit.colMode"), r.mode),
    ...item(t("admin.audit.colModel"), r.model, { mono: true }),
    ...item(t("admin.audit.panel.actor"), r.actor),
    ...item(t("admin.audit.panel.actorId"), r.actor_id, { mono: true, copy: true }),
    ...item(t("admin.audit.panel.ip"), r.ip, { mono: true }),
    ...item(t("admin.audit.panel.target"), r.target, { mono: true }),
    ...item(t("admin.audit.filter.repository"), r.repo, { mono: true }),
    ...item(t("admin.audit.panel.module"), r.module, { mono: true }),
    ...(showWorkspace
      ? [{ key: t("admin.audit.colWorkspace"), value: r.workspace_id || t("admin.audit.noWorkspace"), mono: Boolean(r.workspace_id) }]
      : []),
    ...(r.input_tokens_estimated > 0 ? item(t("admin.audit.statsTokensIn"), r.input_tokens_estimated.toLocaleString(locale)) : []),
    ...(r.output_tokens_estimated > 0 ? item(t("admin.audit.statsTokensOut"), r.output_tokens_estimated.toLocaleString(locale)) : []),
    ...item(t("admin.audit.colDuration"), formatDuration(r.duration_ms)),
    ...item(t("admin.audit.panel.error"), r.error),
    ...item(t("admin.audit.panel.requestId"), r.request_id, { mono: true, copy: true }),
  ];

  const hashes: KeyValueItem[] = [
    ...item(t("admin.audit.panel.questionHash"), r.question_hash, { mono: true, copy: true }),
    ...item(t("admin.audit.panel.responseHash"), r.response_hash, { mono: true, copy: true }),
  ];
  const redaction = dictEntries(r.redaction).map(([k, v]) => ({ key: k, value: v, mono: true }));
  const extra = dictEntries(r.extra).map(([k, v]) => ({ key: k, value: v, mono: true }));
  const files = (r.files_sent ?? []).filter(Boolean);

  return (
    <SidePanel
      open
      onClose={onClose}
      title={r.operation || r.request_id}
      status={r.error ? <StatusPill status="failed" label={t("admin.audit.segment.errors")} /> : undefined}
      onPrevious={onPrevious}
      onNext={onNext}
    >
      <div className="space-y-5">
        <KeyValueList items={what} />

        <Section title={t("admin.audit.panel.stored")}>
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("admin.audit.panel.storedNote")}</p>
          {hashes.length > 0 ? (
            <KeyValueList items={hashes} />
          ) : (
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("admin.audit.panel.noHashes")}</p>
          )}
        </Section>

        {redaction.length > 0 && (
          <Section title={t("admin.audit.panel.redaction")}>
            <KeyValueList items={redaction} />
          </Section>
        )}

        {files.length > 0 && (
          <Section title={t("admin.audit.panel.filesSent", { count: files.length })}>
            <ul role="list" className="m-0 list-none space-y-1 p-0 font-mono text-xs">
              {files.map((f, i) => (
                <li key={`${f}-${i}`} className="break-all">{f}</li>
              ))}
            </ul>
          </Section>
        )}

        {extra.length > 0 && (
          <Section title={t("admin.audit.panel.extra")}>
            <KeyValueList items={extra} />
          </Section>
        )}
      </div>
    </SidePanel>
  );
}
