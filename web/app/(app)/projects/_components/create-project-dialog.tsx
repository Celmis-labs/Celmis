"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";

import { projectsApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import type { QaRepoOption } from "@/lib/use-qa-repos";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { StatusPill } from "@/components/ui/status";
import { Textarea } from "@/components/ui/textarea";

/** The content of the "New project" dialog: name, description, repositories. */
export function CreateProjectDialog({
  repos, repoLabel, onCreated,
}: { repos: QaRepoOption[]; repoLabel: (slug: string) => string; onCreated: () => void }) {
  const token = useToken();
  const t = useT();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [roles, setRoles] = useState<Record<string, string>>({});

  const create = useMutation({
    mutationFn: () => projectsApi.create(token!, {
      name: name.trim(),
      description: description.trim() || null,
      repos: Array.from(selected).map((s) => ({ repo_slug: s, role: roles[s] || null })),
    }),
    onSuccess: () => {
      toast.success(t("projects.toastCreated"));
      onCreated();
    },
    onError: (e) =>
      toast.error(t("projects.toastCreateFailed", { error: e instanceof Error ? e.message : String(e) })),
  });

  const toggle = (slug: string) => {
    const next = new Set(selected);
    if (next.has(slug)) next.delete(slug);
    else next.add(slug);
    setSelected(next);
  };

  // Picking a repository without documentation is allowed (it can be generated
  // later), but its answers stay without semantic search until then.
  const withoutDocs = repos.filter((r) => selected.has(r.slug) && !r.hasVault).map((r) => repoLabel(r.slug));

  return (
    <DialogContent>
      <DialogHeader>
        <DialogTitle>{t("projects.createTitle")}</DialogTitle>
        <DialogDescription>{t("projects.ask.createDescription")}</DialogDescription>
      </DialogHeader>

      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim() && !create.isPending) create.mutate();
        }}
      >
        <div className="space-y-1">
          <Label htmlFor="proj-name">{t("projects.nameLabel")}</Label>
          <Input
            id="proj-name"
            aria-required="true"
            placeholder={t("projects.namePlaceholder")}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="proj-desc">{t("projects.descriptionLabel")}</Label>
          <Textarea
            id="proj-desc"
            placeholder={t("projects.descriptionPlaceholder")}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={2}
            className="min-h-16"
          />
        </div>

        <fieldset className="space-y-1">
          <legend className="mb-1 text-sm font-medium">{t("projects.selectReposLabel")}</legend>
          {repos.length === 0 ? (
            <p className="text-sm text-[var(--color-muted-foreground)]">
              {t("projects.noReposDescription")}{" "}
              <Link href="/repositories" className="text-[var(--color-primary)] underline underline-offset-2">
                {t("projects.ask.addRepository")}
              </Link>
            </p>
          ) : (
            <ul className="max-h-60 divide-y divide-[var(--color-border)] overflow-y-auto rounded-lg border border-[var(--color-border-strong)]">
              {repos.map((r) => (
                <li key={r.slug} className="flex min-h-11 flex-wrap items-center justify-between gap-2 px-3 py-1.5 sm:min-h-10">
                  <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 py-1">
                    <Checkbox checked={selected.has(r.slug)} onChange={() => toggle(r.slug)} />
                    <span className="truncate text-sm">{repoLabel(r.slug)}</span>
                    <StatusPill
                      status={r.hasVault ? "success" : "partial"}
                      label={r.hasVault ? t("projects.ask.docsReady") : t("projects.ask.noDocs")}
                    />
                  </label>
                  {selected.has(r.slug) && (
                    <Input
                      aria-label={t("projects.ask.roleFor", { repo: repoLabel(r.slug) })}
                      placeholder={t("projects.rolePlaceholder")}
                      className="h-11 w-full text-base sm:h-8 sm:w-40 sm:text-sm"
                      value={roles[r.slug] ?? ""}
                      onChange={(e) => setRoles((prev) => ({ ...prev, [r.slug]: e.target.value }))}
                    />
                  )}
                </li>
              ))}
            </ul>
          )}
          {withoutDocs.length > 0 && (
            <p className="text-xs text-[var(--color-muted-foreground)]">
              {t("projects.ask.selectedNoDocs", { repos: withoutDocs.join(", ") })}{" "}
              <Link href="/repositories" className="text-[var(--color-primary)] underline underline-offset-2">
                {t("projects.ask.generateDocs")}
              </Link>
            </p>
          )}
        </fieldset>

        <DialogFooter>
          <Button type="submit" disabled={!name.trim()} loading={create.isPending}>
            {create.isPending ? t("projects.creating") : t("projects.create")}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}
