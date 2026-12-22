"use client";

/**
 * The scope the page edits, as a picker in the header: the workspace defaults
 * first, then every repository as owner/name, with a count beside those that
 * override something.
 */

import { useT } from "@/lib/i18n";
import type { ReviewSettingsOverview } from "@/lib/api";
import { Select, type SelectOption } from "@/components/ui/select";
import type { Scope } from "@/components/review-settings/model";

/** The picker's value for the workspace defaults (a repository slug is never empty). */
export const WORKSPACE_VALUE = "";

export function ScopePicker({
  overview, scope, onChange,
}: {
  overview: ReviewSettingsOverview | undefined;
  scope: Scope;
  onChange: (repo: string | null) => void;
}) {
  const t = useT();
  const repos = [...(overview?.repositories ?? [])].sort((a, b) => a.full_name.localeCompare(b.full_name));
  const setCount = overview?.workspace.set_count ?? 0;
  const options: SelectOption[] = [{
    value: WORKSPACE_VALUE,
    label: t("reviewSettings.scope.globalHint"),
    hint: setCount > 0 ? t("reviewSettings.nav.setCount", { count: setCount }) : undefined,
  }];
  const group = t("reviewSettings.scope.perRepo");
  for (const r of repos) {
    options.push({
      value: r.repo_slug,
      label: r.full_name || r.repo_slug,
      group,
      hint: r.overridden_count > 0
        ? t("reviewSettings.nav.overriddenCount", { count: r.overridden_count })
        : undefined,
    });
  }
  // A link can name a repository that is not (or no longer) in the list.
  if (scope.kind === "repo" && !repos.some((r) => r.repo_slug === scope.slug)) {
    options.push({ value: scope.slug, label: scope.slug, group });
  }
  return (
    <div className="flex min-w-0 items-center gap-2" data-tour="review-settings-scope">
      <label htmlFor="review-settings-scope" className="shrink-0 text-sm text-[var(--color-muted-foreground)]">
        {t("reviewSettings.layout.scopeLabel")}
      </label>
      <Select
        id="review-settings-scope"
        className="w-full min-w-0 sm:w-72"
        value={scope.kind === "repo" ? scope.slug : WORKSPACE_VALUE}
        onChange={(v) => onChange(v === WORKSPACE_VALUE ? null : v)}
        options={options}
      />
    </div>
  );
}
