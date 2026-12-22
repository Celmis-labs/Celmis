/**
 * Code access: the rules the page applies, without React.
 *
 * One rule per team and repository; hidden paths always win over what a team
 * sees. The form here builds the body `PUT /api/access/rules` takes.
 */

import type { AccessRule, AccessRuleIn, AccessVisibility } from "@/lib/api";
import type { RunStatus } from "@/components/ui/status";

/** Quick-add sets for the hidden-paths field: label key and its patterns. */
export const DENY_PRESETS: { key: string; labelKey: string; globs: string[] }[] = [
  { key: "credentials", labelKey: "admin.access.presetCredentials", globs: ["**/credentials/**", "**/*secret*", "**/.env*", "**/vault/**"] },
  { key: "crypto", labelKey: "admin.access.presetCrypto", globs: ["**/crypto/**", "**/cipher/**", "**/algorithm*/**"] },
  { key: "db", labelKey: "admin.access.presetDb", globs: ["**/db/connection*", "**/database.*", "**/*dsn*", "**/migrations/**"] },
];

export type RuleForm = {
  repoSlug: string;
  teamId: string;
  visibility: AccessVisibility;
  deny: string[];
  allow: string[];
  tags: string[];
  note: string;
};

export const EMPTY_RULE: RuleForm = {
  repoSlug: "", teamId: "", visibility: "code", deny: [], allow: [], tags: [], note: "",
};

export function formOf(rule: AccessRule): RuleForm {
  return {
    repoSlug: rule.repo_slug,
    teamId: rule.team_id,
    visibility: rule.visibility,
    deny: [...rule.deny_globs],
    allow: [...rule.allow_globs],
    tags: [...rule.sensitivity_tags],
    note: rule.note,
  };
}

export function bodyOf(form: RuleForm): AccessRuleIn {
  return {
    team_id: form.teamId,
    repo_slug: form.repoSlug.trim(),
    visibility: form.visibility,
    deny_globs: form.deny,
    allow_globs: form.allow,
    sensitivity_tags: form.tags,
    note: form.note.trim(),
  };
}

export function canSave(form: RuleForm): boolean {
  return form.repoSlug.trim() !== "" && form.teamId !== "";
}

/** The rule this pair already has, if any: saving then replaces it. */
export function ruleFor(
  rules: readonly AccessRule[], repoSlug: string, teamId: string,
): AccessRule | undefined {
  if (!repoSlug || !teamId) return undefined;
  return rules.find((r) => r.repo_slug === repoSlug && r.team_id === teamId);
}

/** A preset added to the hidden paths, keeping what is there, without repeats. */
export function mergeGlobs(current: readonly string[], add: readonly string[]): string[] {
  return Array.from(new Set([...current, ...add]));
}

/** Rules in the order the table lists them: by repository, then by team. */
export function sortRules(rules: readonly AccessRule[]): AccessRule[] {
  return [...rules].sort((a, b) =>
    a.repo_slug.localeCompare(b.repo_slug) || (a.team_name ?? "").localeCompare(b.team_name ?? ""));
}

export type CodeAccessRow =
  | { kind: "rule"; id: string; rule: AccessRule }
  | { kind: "unruled"; id: string; slug: string; label: string };

/** The repositories the notice counts, as rows: the API names them by slug or by
 *  full name, the table shows the full name. */
export function unruledRows(
  names: readonly string[], repos: readonly { slug: string; full_name?: string | null }[],
): CodeAccessRow[] {
  return names.map((name) => {
    const repo = repos.find((r) => r.slug === name || r.full_name === name);
    const slug = repo?.slug ?? name;
    return { kind: "unruled", id: `unruled:${slug}`, slug, label: repo?.full_name || slug };
  });
}

/** A rule names its repository by slug; the table says it the way the rule
 *  dialog lists it, by its full name, and falls back to the slug. */
export function repoLabel(
  slug: string, repos: readonly { slug: string; full_name?: string | null }[],
): string {
  return repos.find((r) => r.slug === slug)?.full_name || slug;
}

/** What a team sees, as a state pill: full code is fine, structure only is a
 *  partial view, nothing is skipped. The label always says it as well. */
export function seesStatus(v: AccessVisibility): RunStatus {
  return v === "code" ? "success" : v === "metadata" ? "partial" : "skipped";
}
