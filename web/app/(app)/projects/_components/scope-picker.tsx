"use client";

// Page-local until the shared ScopePicker (F3) lands; replace then.

import Link from "next/link";
import { useMemo } from "react";

import { Select, type SelectOption } from "@/components/ui/select";
import { useT } from "@/lib/i18n";
import type { ProjectOut } from "@/lib/api";
import type { QaRepoOption } from "@/lib/use-qa-repos";

export type Scope = { kind: "project"; id: string } | { kind: "repo"; slug: string };

export const scopeValue = (s: Scope | null): string =>
  s ? (s.kind === "project" ? `project:${s.id}` : `repo:${s.slug}`) : "";

export function parseScope(v: string): Scope | null {
  if (v.startsWith("project:")) return { kind: "project", id: v.slice(8) };
  if (v.startsWith("repo:")) return { kind: "repo", slug: v.slice(5) };
  return null;
}

/**
 * What a question is asked against: a project (all its repositories) or one
 * repository. Repositories without generated documentation say so in the
 * list, and the picked one links to where it is generated.
 */
export function ScopePicker({
  projects,
  repos,
  repoLabel,
  value,
  onChange,
  id,
}: {
  projects: ProjectOut[];
  repos: QaRepoOption[];
  repoLabel: (slug: string) => string;
  value: Scope | null;
  onChange: (s: Scope | null) => void;
  id?: string;
}) {
  const t = useT();
  const options = useMemo<SelectOption[]>(
    () => [
      ...projects.map((p) => ({
        value: `project:${p.id}`,
        label: p.name,
        group: t("projects.ask.scopeProjects"),
        hint: t("projects.ask.scopeRepoCount", { count: p.repos.length }),
      })),
      ...repos.map((r) => ({
        value: `repo:${r.slug}`,
        label: repoLabel(r.slug),
        group: t("projects.ask.scopeRepos"),
        hint: r.hasVault ? undefined : t("projects.ask.noDocsShort"),
      })),
    ],
    [projects, repos, repoLabel, t],
  );

  const picked = value?.kind === "repo" ? repos.find((r) => r.slug === value.slug) : undefined;

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
      <Select
        id={id}
        className="max-w-full sm:min-w-56"
        value={scopeValue(value)}
        onChange={(v) => onChange(parseScope(v))}
        options={options}
        placeholder={t("projects.ask.scopePlaceholder")}
      />
      {picked && !picked.hasVault && (
        <span className="text-xs text-[var(--color-muted-foreground)]">
          {t("projects.ask.noDocsPicked")}{" "}
          <Link href="/repositories" className="font-medium text-[var(--color-primary)] underline underline-offset-2">
            {t("projects.ask.generateDocs")}
          </Link>
        </span>
      )}
    </div>
  );
}
