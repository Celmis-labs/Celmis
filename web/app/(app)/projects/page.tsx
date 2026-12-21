"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { FolderTreeIcon, GitBranchIcon, PlusIcon } from "lucide-react";
import { toast } from "sonner";

import { projectsApi } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useQaRepos } from "@/lib/use-qa-repos";
import { useT } from "@/lib/i18n";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button, buttonVariants } from "@/components/ui/button";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { withReturnFocus } from "./_components/return-focus";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryState } from "@/components/ui/query-state";
import { AskComposer } from "./_components/ask-composer";
import { CreateProjectDialog } from "./_components/create-project-dialog";
import { ProjectsTable } from "./_components/projects-table";
import { useRepoNames } from "./_components/repo-names";

export default function ProjectsPage() {
  const token = useToken();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const t = useT();
  const { confirm: confirmRaw, dialog } = useConfirm();
  const confirm = withReturnFocus(confirmRaw);
  const repoLabel = useRepoNames();

  const projects = useQuery({
    queryKey: ["projects"],
    queryFn: () => projectsApi.list(token!),
    enabled: !!token,
  });

  // Every workspace repo, with whether it has generated documentation.
  const repos = useQaRepos();
  const docsBySlug = new Map(repos.options.map((r) => [r.slug, r.hasVault]));

  const deleteMut = useMutation({
    mutationFn: (id: string) => projectsApi.delete(token!, id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["projects"] });
      toast.success(t("projects.toastDeleted"));
    },
    onError: (e) =>
      toast.error(t("projects.toastDeleteFailed", { error: e instanceof Error ? e.message : String(e) })),
  });

  const noRepos = !!token && !repos.isLoading && repos.options.length === 0;

  return (
    <PageShell width="wide">
      <PageHeader
        title={t("projects.ask.pageTitle")}
        actions={
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogTrigger asChild>
              <Button>
                <PlusIcon aria-hidden />
                {t("projects.newProject")}
              </Button>
            </DialogTrigger>
            <CreateProjectDialog
              repos={repos.options}
              repoLabel={repoLabel}
              onCreated={() => {
                setOpen(false);
                qc.invalidateQueries({ queryKey: ["projects"] });
              }}
            />
          </Dialog>
        }
        tabs={<SectionTabs set="qa" />}
      />

      {noRepos ? (
        <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
          <EmptyState
            icon={GitBranchIcon}
            title={t("projects.noReposTitle")}
            description={t("projects.noReposDescription")}
            action={
              <Link href="/repositories" className={buttonVariants({ variant: "outline" })}>
                {t("projects.ask.addRepository")}
              </Link>
            }
          />
        </div>
      ) : (
        <>
          <AskComposer
            projects={projects.data ?? []}
            repos={repos.options}
            repoLabel={repoLabel}
          />

          <section aria-labelledby="projects-heading" className="space-y-2">
            <h2 id="projects-heading" className="text-sm font-semibold">{t("projects.ask.projectsHeading")}</h2>
            <QueryState
              query={projects}
              skeleton={4}
              empty={{
                icon: FolderTreeIcon,
                title: t("projects.noProjects"),
                description: t("projects.ask.noProjectsHint"),
              }}
            >
              {(data) => (
                <ProjectsTable
                  projects={data}
                  docsReady={(slug) => docsBySlug.get(slug)}
                  onDelete={async (p) => {
                    const ok = await confirm({
                      title: t("projects.confirmDelete", { name: p.name }),
                      confirmLabel: t("common.delete"),
                      danger: true,
                    });
                    if (ok) deleteMut.mutate(p.id);
                  }}
                />
              )}
            </QueryState>
          </section>
        </>
      )}
      {dialog}
    </PageShell>
  );
}
