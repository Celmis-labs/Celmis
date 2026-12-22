// Page-local: no shared component for this yet.
"use client";

/**
 * What the side panel shows for one row of the dependencies table: the facts,
 * the repositories it touches, the advisories (or the hygiene evidence), and
 * the hand-off to an agent session.
 */

import { BotIcon, ChevronDownIcon, LayersIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Tag } from "@/components/ui/badge";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { KeyValueList, type KeyValueItem } from "@/components/ui/key-value";
import { useT } from "@/lib/i18n";
import type { DepFinding, DepVuln } from "@/lib/api";
import { SeverityPill } from "./severity-pill";
import {
  findingSources, REC_KEY, toSevWord, vulnMeta, type DepRow,
} from "./model";

export function RowDetail({ row }: { row: DepRow }) {
  const t = useT();
  const sources = findingSources(row.findings);
  const subprojects = new Map<string, string>();
  for (const f of row.findings) {
    const sp = f.vulns.map((v) => vulnMeta(v).subproject).find(Boolean);
    if (sp) subprojects.set(f.repo_slug, sp);
  }
  const vulns = new Map<string, DepVuln>();
  for (const f of row.findings) for (const v of f.vulns) if (!vulns.has(v.id)) vulns.set(v.id, v);

  const facts: KeyValueItem[] = row.kind === "hygiene"
    ? [
        { key: t("deps.col.kind"), value: t(`deps.hygieneKind.${row.hygieneKind}`) },
        { key: t("deps.col.ecosystem"), value: row.ecosystem },
        { key: t("deps.detail.items"), value: String(row.count) },
      ]
    : [
        { key: t("deps.col.ecosystem"), value: row.ecosystem },
        { key: t("deps.detail.installed"), value: row.installed, mono: true, copy: true as const },
        ...(row.target
          ? [{ key: t("deps.detail.fix"), value: row.target, mono: true, copy: true as const }]
          : []),
        { key: t("deps.detail.latest"), value: row.findings[0]?.latest_version ?? "?", mono: true },
        { key: t("deps.detail.outdated"), value: t(`deps.outdated.${row.findings[0]?.outdated ?? "none"}`) },
        ...(row.recommendation
          ? [{ key: t("deps.col.action"), value: t(REC_KEY[row.recommendation]) }]
          : []),
        ...(sources.length
          ? [{ key: t("deps.detail.sources"), value: (
              <span className="flex flex-wrap gap-1">{sources.map((s) => <Tag key={s}>{s}</Tag>)}</span>
            ) }]
          : []),
        ...(row.dev || row.transitive
          ? [{ key: t("deps.detail.flags"), value: (
              <span className="flex flex-wrap gap-1">
                {row.dev && <Tag>{t("deps.dev")}</Tag>}
                {/* `title` rather than a tooltip: this explanation is a
                    sentence, not a label. */}
                {row.transitive && (
                  <Tag title={t("deps.transitiveHint")} className="cursor-help">
                    <LayersIcon aria-hidden />{t("deps.transitive")}
                  </Tag>
                )}
              </span>
            ) }]
          : []),
      ];

  return (
    <div className="space-y-5">
      <KeyValueList items={facts} />

      <section aria-labelledby="deps-detail-repos">
        <h3 id="deps-detail-repos" className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">
          {t("deps.detail.repos")}
        </h3>
        <ul className="space-y-1 text-sm">
          {row.repos.map((r) => (
            <li key={r} className="flex min-w-0 flex-wrap items-baseline gap-x-2">
              <span className="min-w-0 break-all font-mono text-xs">{r}</span>
              {subprojects.get(r) && (
                <span className="text-xs text-[var(--color-muted-foreground)]">{subprojects.get(r)}</span>
              )}
            </li>
          ))}
        </ul>
      </section>

      {row.kind === "hygiene" ? (
        <section aria-labelledby="deps-detail-hygiene">
          <h3 id="deps-detail-hygiene" className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">
            {t("deps.hygieneTitle")}
          </h3>
          <p className="mb-2 text-xs text-[var(--color-muted-foreground)]">{t("deps.hygieneDesc")}</p>
          <ul className="space-y-2">
            {row.hygiene.slice(0, 60).map((item, i) => (
              <li key={`${item.repo}-${item.package}-${i}`}
                className="rounded-md border border-[var(--color-border)] p-2 text-xs wrap-anywhere">
                <div className="flex flex-wrap items-center gap-2">
                  <SeverityPill sev={toSevWord(item.severity)} />
                  <code className="font-medium">{item.package}</code>
                  <span className="text-[var(--color-muted-foreground)]">{item.ecosystem}</span>
                </div>
                <p className="mt-0.5">{item.detail}</p>
                <p className="mt-0.5 font-mono text-2xs text-[var(--color-muted-foreground)]">
                  {item.location}{item.line ? `:${item.line}` : ""}
                </p>
                {/* The line itself. Without it this row is a claim about a
                    file, and a deterministic check whose evidence cannot be
                    looked at reads exactly like a guess. */}
                {item.excerpt && (
                  <code className="mt-1 block overflow-x-auto whitespace-pre rounded bg-[var(--color-muted)] p-1.5 text-2xs">
                    {item.excerpt}
                  </code>
                )}
              </li>
            ))}
          </ul>
          {row.hygiene.length > 60 && (
            <p className="mt-1 text-xs text-[var(--color-muted-foreground)]">
              {t("deps.hygieneTruncated", { shown: "60", total: String(row.hygiene.length) })}
            </p>
          )}
        </section>
      ) : vulns.size > 0 ? (
        <section aria-labelledby="deps-detail-vulns">
          <h3 id="deps-detail-vulns" className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">
            {t("deps.detail.advisories", { count: vulns.size })}
          </h3>
          <ul className="space-y-1.5">
            {[...vulns.values()].map((v) => (
              <li key={v.id} className="rounded-md border border-[var(--color-border)] bg-[var(--color-muted)]/30 px-2 py-1.5 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  {/* Not every source ships an advisory URL (npm's chain
                      entries, abandoned-package notices) — an empty href would
                      silently reload this page. */}
                  {v.url ? (
                    <a href={v.url} target="_blank" rel="noreferrer" className="font-mono underline">
                      {v.cve || v.id}
                    </a>
                  ) : (
                    <span className="font-mono">{v.cve || v.id}</span>
                  )}
                  <SeverityPill sev={toSevWord(v.severity)} />
                  <Tag>{vulnMeta(v).source || "osv"}</Tag>
                  {v.fixed_in
                    ? <span className="text-[var(--color-success)]">{t("deps.fixedIn", { version: v.fixed_in })}</span>
                    : <span className="text-[var(--color-warning)]">{t("deps.noFixYet")}</span>}
                </div>
                {v.summary && <p className="mt-0.5 text-[var(--color-muted-foreground)]">{v.summary}</p>}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

/** The panel's primary action: hand the package to an agent session. One
 *  repository is one button; several are a menu of them. */
export function FixFromHere({ row, onFix }: { row: DepRow; onFix: (f: DepFinding) => void }) {
  const t = useT();
  if (row.kind === "hygiene" || row.recommendation === "ok" || row.findings.length === 0) return null;
  const label = t("deps.fixOne");
  if (row.findings.length === 1) {
    return (
      <Button className="w-full sm:w-auto" onClick={() => onFix(row.findings[0])}>
        <BotIcon aria-hidden />{label}
      </Button>
    );
  }
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button className="w-full sm:w-auto">
          <BotIcon aria-hidden />{label}<ChevronDownIcon aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="max-h-72 overflow-y-auto">
        {row.findings.map((f) => (
          <DropdownMenuItem key={f.id} onSelect={() => onFix(f)}>
            <span className="font-mono text-xs">{f.repo_slug}</span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
