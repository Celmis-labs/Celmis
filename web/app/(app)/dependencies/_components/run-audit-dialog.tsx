// Page-local: no shared component for this yet.
"use client";

/**
 * "Run audit": what the next run covers, in one dialog.
 *
 * The scope used to sit in the page header and in a card of its own, which
 * pushed everything an engineer came for below the fold. It is still shown in
 * full before a run: "which repos are these numbers from" has to stay
 * answerable. The branch override is for this run only and is never saved.
 */

import { GitBranchIcon, InfoIcon } from "lucide-react";

import { BranchCombobox } from "@/components/branch-combobox";
import { RepoBranchTable } from "@/components/repo-branch-table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Callout } from "@/components/ui/callout";
import { FormDialog } from "@/components/ui/form-dialog";
import { InlineHelp } from "@/components/ui/inline-help";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import type { AuditScopeState, ScopeMode } from "./use-audit-scope";

export type ReportEngineChoice = "none" | "api" | "claude_code";

export function RunAuditDialog({
  open, onOpenChange, scope, autoReport, onAutoReportChange, submitting, onRun, restart,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  scope: AuditScopeState;
  autoReport: ReportEngineChoice;
  onAutoReportChange: (v: ReportEngineChoice) => void;
  submitting: boolean;
  onRun: () => void;
  /** The last run stopped reporting: the button restarts it instead. */
  restart: boolean;
}) {
  const t = useT();
  const token = useToken();
  const {
    scopeMode, setScopeMode, scopeProjectId, setScopeProjectId, ownerScope, setOwnerScope,
    developerScope, setDeveloperScope, repoScope, setRepoScope,
    projects, developers, allRepos, ownerOptions, developerRepos, scopeIncomplete, scopeCount,
    scopedRepos, branchForRun, probedSlugs, branchUnionKey, searchBranchUnion, overrideUnknown,
    setBranchOverride,
  } = scope;

  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      size="md"
      title={t("deps.runDialogTitle")}
      description={t("deps.runDialogDesc")}
      submitLabel={restart ? t("deps.restartAudit") : t("deps.runAudit")}
      submitting={submitting}
      submitDisabled={scopeIncomplete}
      onSubmit={onRun}
    >
      <section className="space-y-3" aria-labelledby="deps-run-scope-title">
        <div>
          <h3 id="deps-run-scope-title" className="text-sm font-semibold">{t("deps.scopeTitle")}</h3>
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("deps.scopeDesc")}</p>
          {/* The branch answer belongs here: "why is a vulnerability I
              already fixed still listed" is asked while looking at the scope. */}
          <InlineHelp question={t("deps.helpBranchTitle")}>
            {t("deps.helpBranchBody")}
          </InlineHelp>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Label htmlFor="deps-scope" className="shrink-0 text-xs text-[var(--color-muted-foreground)]">
            {t("deps.scopeLabel")}
          </Label>
          <Select
            id="deps-scope"
            className="min-w-0 flex-1 sm:max-w-72"
            value={scopeMode === "project" ? `project:${scopeProjectId}` : scopeMode}
            onChange={(v) => {
              if (v.startsWith("project:")) {
                setScopeMode("project");
                setScopeProjectId(v.slice("project:".length));
              } else {
                setScopeMode(v as ScopeMode);
              }
            }}
            options={[
              { value: "all", label: t("deps.scopeAll") },
              ...(projects.data ?? []).map((p) => ({
                value: `project:${p.id}`,
                label: t("deps.scopeProjectOption", { name: p.name }),
              })),
              { value: "repos", label: t("deps.scopePickRepos") },
              { value: "owner", label: t("deps.scopeByOwner") },
              { value: "developer", label: t("deps.scopeByDeveloper") },
            ]}
          />
          <Badge variant={scopeIncomplete ? "destructive" : "brand"} className="shrink-0 text-2xs">
            {t("deps.scopeCount", { count: String(scopeCount) })}
          </Badge>
        </div>

        {scopeMode === "developer" && (
          <div>
            <Label htmlFor="deps-scope-developer">{t("deps.scopeDeveloper")}</Label>
            {(developers.data ?? []).length > 0 ? (
              <div id="deps-scope-developer" className="mt-1 flex flex-wrap gap-2">
                {(developers.data ?? []).filter((d) => !d.is_robot).map((d) => {
                  const on = developerScope.includes(d.identity);
                  return (
                    <Button
                      key={d.identity}
                      type="button"
                      variant={on ? "default" : "outline"}
                      size="sm"
                      aria-pressed={on}
                      className="max-w-full"
                      // The grouped identities, spelled out. A merge that
                      // cannot be inspected is a merge nobody can correct.
                      title={d.aliases.length ? [d.identity, ...d.aliases].join("\n") : d.identity}
                      onClick={() =>
                        setDeveloperScope((cur) =>
                          on ? cur.filter((x) => x !== d.identity) : [...cur, d.identity])}
                    >
                      <span className="truncate">{d.display_name || d.identity}</span>
                      <span className="ml-1.5 shrink-0 opacity-60">{d.repo_count}</span>
                      {d.aliases.length > 0 && (
                        <span className="ml-1 shrink-0 opacity-60">
                          {t("deps.scopeDeveloperAliases", { count: d.aliases.length + 1 })}
                        </span>
                      )}
                    </Button>
                  );
                })}
              </div>
            ) : (
              // Ownership is computed, not fetched — an empty list means the
              // snapshot has never been built, which is a thing to go and do
              // rather than an error to report.
              <p className="text-xs text-[var(--color-muted-foreground)]">
                {developers.isLoading ? t("deps.scopeDeveloperLoading") : t("deps.scopeDeveloperEmpty")}
              </p>
            )}
            {developerScope.length > 0 && (
              <p className="mt-1 text-xs text-[var(--color-primary)]">
                {t("deps.scopeDeveloperPicked", {
                  repos: developerRepos.length,
                  people: developerScope.length,
                })}
              </p>
            )}
            <p className="mt-1 text-xs text-[var(--color-muted-foreground)]">{t("deps.scopeDeveloperHint")}</p>
          </div>
        )}

        {scopeMode === "owner" && (
          <div>
            <Label htmlFor="deps-scope-owner">{t("deps.scopeOwner")}</Label>
            {ownerOptions.length > 0 ? (
              <Select
                id="deps-scope-owner"
                value={ownerScope}
                onChange={setOwnerScope}
                options={ownerOptions}
                className="w-full"
                placeholder={t("deps.scopeOwnerPlaceholder")}
              />
            ) : (
              // No registered repo carries an "owner/name" — nothing to
              // offer, so the field stays free text rather than an empty menu.
              <Input id="deps-scope-owner" placeholder="owner / bitbucket-username"
                value={ownerScope} onChange={(e) => setOwnerScope(e.target.value)} />
            )}
            <p className="mt-1 text-xs text-[var(--color-muted-foreground)]">{t("deps.scopeOwnerHint")}</p>
          </div>
        )}

        {scopeMode === "repos" && (
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <Label>{t("deps.scopeRepos")}</Label>
              <div className="flex flex-wrap gap-1">
                <Button type="button" size="sm" variant="ghost" className="h-11 sm:h-8"
                  onClick={() => setRepoScope(new Set(allRepos.map((r) => r.slug)))}>
                  {t("deps.scopeSelectAll")}
                </Button>
                <Button type="button" size="sm" variant="ghost" className="h-11 sm:h-8"
                  disabled={repoScope.size === 0} onClick={() => setRepoScope(new Set())}>
                  {t("deps.scopeClear")}
                </Button>
              </div>
            </div>
            <div className="mt-1 grid gap-1 sm:grid-cols-2">
              {allRepos.map((r) => (
                <label key={r.slug} className="flex min-h-11 min-w-0 items-center gap-2 text-sm sm:min-h-0">
                  <Checkbox checked={repoScope.has(r.slug)}
                    onChange={(e) => {
                      const next = new Set(repoScope);
                      if (e.target.checked) next.add(r.slug); else next.delete(r.slug);
                      setRepoScope(next);
                    }} />
                  <span className="min-w-0 flex-1 truncate">{r.full_name}</span>
                  {/* The ref this repo's manifests are read from, on the
                      same line as the tick that includes it. */}
                  <code className={`shrink-0 text-2xs ${branchForRun
                    ? "text-[var(--color-primary)]"
                    : "text-[var(--color-muted-foreground)]"}`}>
                    {branchForRun || r.branch || t("deps.branchProviderDefault")}
                  </code>
                </label>
              ))}
            </div>
            <p className="mt-1 text-xs text-[var(--color-muted-foreground)]">{t("deps.scopeReposHint")}</p>
          </div>
        )}

        {/* Only once the project list has actually loaded — otherwise the
            first paint accuses a perfectly fine project of being empty. */}
        {scopeMode === "project" && scopeIncomplete && !projects.isPending && (
          <Callout tone="warning">{t("deps.scopeProjectEmpty")}</Callout>
        )}
        {scopeIncomplete && (
          <p role="alert" className="text-xs text-[var(--color-destructive)]">{t("deps.scopeIncomplete")}</p>
        )}
      </section>

      {/* ── Which branch the audit reads ──────────────────────────────
          Until this was written down, "why is this vulnerability still
          listed" had no visible answer: the audit clones each repo at the
          branch stored on its registration, which is a setting three pages
          away from here. */}
      <section className="space-y-2 rounded-md border border-[var(--color-border)] p-3">
        <div className="flex flex-wrap items-center gap-2">
          <GitBranchIcon aria-hidden className="h-4 w-4 shrink-0" />
          <h3 className="text-xs font-medium">{t("deps.branchTitle")}</h3>
          {branchForRun && (
            <Badge variant="brand" className="text-2xs wrap-anywhere">
              {t("deps.branchOverrideActive", { branch: branchForRun })}
            </Badge>
          )}
        </div>
        <p className="text-xs text-[var(--color-muted-foreground)]">{t("deps.branchNote")}</p>
        <div>
          <Label htmlFor="deps-branch-override">{t("deps.branchOverrideLabel")}</Label>
          {/* One control, not two. The list comes from the repositories in
              scope, so typing is only needed for a branch none of them has. */}
          <BranchCombobox
            id="deps-branch-override"
            value={branchForRun}
            onChange={setBranchOverride}
            search={searchBranchUnion}
            queryKey={branchUnionKey}
            leadingOptions={[{ value: "", label: t("deps.branchKeepEach") }]}
            allowCustom
            disabled={!token || probedSlugs.length === 0}
            className="w-full"
            placeholder={t("deps.branchKeepEach")}
          />
          {/* A branch nobody has is the quiet failure this warns about: the
              run falls back to each repo's own ref and reads something other
              than what the field says. */}
          {branchForRun && overrideUnknown && (
            <p className="mt-1 text-xs text-[var(--color-destructive)]">
              {t("deps.branchUnknown", { branch: branchForRun })}
            </p>
          )}
          <p className="mt-1 text-xs text-[var(--color-muted-foreground)]">{t("deps.branchOverrideHint")}</p>
        </div>
        {/* Per-repo resolution. In "pick repos" mode the checkbox list above
            already carries it, so repeating it would be a second list to
            keep in sync. */}
        {scopeMode !== "repos" && scopedRepos.length > 0 && (
          <div>
            <div className="text-xs font-medium">{t("deps.branchPerRepoTitle")}</div>
            <div className="mt-1">
              <RepoBranchTable repos={scopedRepos} overrideBranch={branchForRun} />
            </div>
          </div>
        )}
      </section>

      <section className="space-y-2">
        <Label htmlFor="deps-auto-report">{t("deps.runDialogAiReport")}</Label>
        <Select
          id="deps-auto-report"
          className="w-full sm:max-w-72"
          value={autoReport}
          onChange={(v) => onAutoReportChange(v as ReportEngineChoice)}
          options={[
            { value: "none", label: t("deps.autoReportNone") },
            { value: "api", label: t("deps.autoReportApi") },
            { value: "claude_code", label: t("deps.autoReportClaude") },
          ]}
        />
        {/* The audit itself never calls a model; this sentence is the promise. */}
        <p className="flex items-start gap-1.5 text-xs text-[var(--color-muted-foreground)]">
          <InfoIcon aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{t("deps.engineNote")}</span>
        </p>
      </section>
    </FormDialog>
  );
}
