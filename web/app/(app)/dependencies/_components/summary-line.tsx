// Page-local: no shared component for this yet.
"use client";

/**
 * One line that says what the table is made of, and the details behind it.
 *
 *   Last audit: 3 of 3 repositories · 27 Oct · ⚠ Not checked: cargo   Details ▸
 *
 * "Coverage and sources", the skipped repositories and the version-drift
 * buckets used to be three cards between the header and the packages. They
 * are the Details of this line. What must never be quiet is a gap: an
 * ecosystem nobody audited reports zero vulnerabilities exactly like a clean
 * one, so the line says so in the warning colour, with an icon, before anyone
 * opens Details.
 */

import { useId, useState } from "react";
import { ChevronDownIcon, ChevronRightIcon, TriangleAlertIcon } from "lucide-react";

import { Tag } from "@/components/ui/badge";
import { Callout } from "@/components/ui/callout";
import { KeyValueList } from "@/components/ui/key-value";
import { RUN_STATUS_LABEL_KEY, StatusPill } from "@/components/ui/status";
import { useI18n } from "@/lib/i18n";
import type { DepAuditRun, HygieneItem } from "@/lib/api";

export type NativeCheck = {
  repo?: string;
  ecosystem: string;
  tool: string;
  subproject: string;
  /** checked — the tool ran; not_checked — it isn't installed / no lock file;
   *  failed — it ran but produced nothing we could read; partial — it saw the
   *  direct dependencies but not the transitive tree. */
  status: string;
  reason?: string;
  findings?: number;
};

/** The audit carries provenance inside its JSONB summary that `lib/api.ts`
 *  predates; read through a narrow local view rather than widening a shared
 *  type other pages depend on. */
export type DepsSummaryExtra = {
  sources?: Record<string, number>;
  not_checked?: NativeCheck[];
  transitive?: number;
  transitive_vulnerable?: number;
  /** Pure version distance, counted independently of vulnerabilities. */
  drift?: Record<string, number>;
  /** What to do — the same buckets the recommendation column uses. */
  groups?: Record<string, number>;
  hygiene?: { total?: number; by_kind?: Record<string, number>; items?: HygieneItem[] };
};

export function summaryExtra(run: DepAuditRun | null | undefined): DepsSummaryExtra {
  return (run?.summary ?? {}) as DepsSummaryExtra;
}

export function SummaryLine({
  run, previous,
}: {
  run: DepAuditRun;
  /** A newer audit is running: these numbers are from the one before it. */
  previous: boolean;
}) {
  const { t, locale } = useI18n();
  const [open, setOpen] = useState(false);
  const detailsId = useId();
  const s = run.summary;
  const extra = summaryExtra(run);

  const notChecked = extra.not_checked ?? [];
  const ecosystems = Array.from(new Set(notChecked.map((c) => c.ecosystem)));
  const skipped = s.repos_skipped ?? [];
  const partial = notChecked.length > 0 || skipped.length > 0;
  const sourceCounts = Object.entries(extra.sources ?? {}).sort((a, b) => b[1] - a[1]);
  const drift = extra.drift ?? {};
  const groups = extra.groups ?? {};
  const hygiene = extra.hygiene;

  // The interface language, not the browser's: a Ukrainian interface on an
  // English browser should not date its audit "10/27/26".
  const when = (() => {
    const d = new Date(run.updated_at);
    if (Number.isNaN(d.getTime())) return run.updated_at;
    try {
      return new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", year: "numeric" }).format(d);
    } catch {
      return d.toLocaleDateString();
    }
  })();

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm">
        {partial && (
          <StatusPill status="partial" icon label={t(RUN_STATUS_LABEL_KEY.partial)} />
        )}
        <span>
          {t("deps.summary.last", {
            done: String(s.repos_scanned ?? 0),
            total: String(s.repos_total ?? 0),
          })}
        </span>
        <span className="text-[var(--color-muted-foreground)]">{when}</span>
        {previous && <Tag>{t("deps.summary.previous")}</Tag>}
        {ecosystems.length > 0 && (
          <span className="inline-flex items-center gap-1 font-medium text-[var(--color-warning)]">
            <TriangleAlertIcon aria-hidden className="size-3.5 shrink-0" />
            {t("deps.summary.notChecked", { list: ecosystems.join(", ") })}
          </span>
        )}
        {skipped.length > 0 && (
          <span className="inline-flex items-center gap-1 font-medium text-[var(--color-warning)]">
            <TriangleAlertIcon aria-hidden className="size-3.5 shrink-0" />
            {t("deps.skippedTitle", { n: String(skipped.length) })}
          </span>
        )}
        <button
          type="button"
          aria-expanded={open}
          aria-controls={detailsId}
          onClick={() => setOpen((v) => !v)}
          className="-my-1.5 inline-flex min-h-9 items-center gap-0.5 rounded-md px-1.5 text-sm font-medium text-[var(--color-primary)] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:ml-auto"
        >
          {t("deps.summary.details")}
          {open ? <ChevronDownIcon aria-hidden className="size-4" /> : <ChevronRightIcon aria-hidden className="size-4" />}
        </button>
      </div>

      {open && (
        <div id={detailsId} className="grid gap-5 rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-4 md:grid-cols-2">
          <section className="space-y-2">
            <h3 className="text-sm font-semibold">{t("deps.coverageTitle")}</h3>
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("deps.coverageDesc")}</p>
            {sourceCounts.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-xs text-[var(--color-muted-foreground)]">{t("deps.sourcesLabel")}</span>
                {sourceCounts.map(([name, count]) => (
                  <Tag key={name} className="font-mono">{name} · {count}</Tag>
                ))}
              </div>
            )}
            {notChecked.length === 0 ? (
              <p className="text-xs text-[var(--color-muted-foreground)]">{t("deps.coverageAllChecked")}</p>
            ) : (
              <div className="space-y-1.5">
                <p className="text-xs font-medium text-[var(--color-warning)]">
                  {t("deps.notCheckedTitle", { n: String(notChecked.length) })}
                </p>
                <ul className="space-y-1 text-xs">
                  {notChecked.slice(0, 30).map((c, i) => (
                    <li key={`${c.repo}-${c.ecosystem}-${c.subproject}-${i}`}
                      className="flex flex-wrap items-baseline gap-1.5 wrap-anywhere">
                      <Tag>{c.ecosystem}</Tag>
                      {/* "partial" is in this list because a scan that saw the
                          direct dependencies and not the tree is genuinely
                          incomplete — but calling it "not checked" would
                          understate it in the other direction. */}
                      {c.status === "partial" && <Tag>{t("deps.checkPartial")}</Tag>}
                      <code className="opacity-80">{c.tool}</code>
                      {c.repo && (
                        <span className="text-[var(--color-muted-foreground)]">
                          {c.repo}{c.subproject ? `/${c.subproject}` : ""}
                        </span>
                      )}
                      <span className="text-[var(--color-muted-foreground)]">
                        — {c.reason || t("deps.notCheckedNoReason")}
                      </span>
                    </li>
                  ))}
                </ul>
                <p className="text-xs text-[var(--color-muted-foreground)]">{t("deps.notCheckedHint")}</p>
              </div>
            )}
            {skipped.length > 0 && (
              <Callout tone="warning">
                <p className="font-medium">{t("deps.skippedTitle", { n: String(skipped.length) })}</p>
                <ul className="mt-1 space-y-0.5 wrap-anywhere">
                  {skipped.map((slug) => (
                    <li key={slug}>
                      <span className="font-mono">{slug}</span>
                      {s.skip_reasons?.[slug] ? ` — ${s.skip_reasons[slug]}` : ""}
                    </li>
                  ))}
                </ul>
                <p className="mt-1 opacity-80">{t("deps.skippedHint")}</p>
              </Callout>
            )}
          </section>

          <section className="space-y-2">
            <h3 className="text-sm font-semibold">{t("deps.driftTitle")}</h3>
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("deps.driftDesc")}</p>
            <KeyValueList
              items={[
                { key: t("deps.statPackages"), value: String(s.packages ?? 0) },
                { key: t("deps.groupUpdateNow"), value: String(groups.update_now ?? 0) },
                { key: t("deps.groupPlanMajor"), value: String(drift.major ?? 0) },
                { key: t("deps.groupUpdateSafe"), value: String((drift.minor ?? 0) + (drift.patch ?? 0)) },
                {
                  key: t("deps.groupCurrent"),
                  value: (drift.unknown ?? 0) > 0
                    ? `${drift.none ?? 0} · ${t("deps.groupCurrentUnknown", { n: String(drift.unknown ?? 0) })}`
                    : String(drift.none ?? 0),
                },
                // The whole point of the native auditors: packages nobody
                // declared, pulled in by something that was.
                { key: t("deps.statTransitive"), value: `${extra.transitive_vulnerable ?? 0}/${extra.transitive ?? 0}` },
              ]}
            />
            {(hygiene?.total ?? 0) > 0 && (
              <div className="flex flex-wrap gap-1.5 pt-1">
                {Object.entries(hygiene?.by_kind ?? {}).filter(([, n]) => n > 0).map(([k, n]) => (
                  <Tag key={k}>{t(`deps.hygieneKind.${k}`)} · {n}</Tag>
                ))}
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
