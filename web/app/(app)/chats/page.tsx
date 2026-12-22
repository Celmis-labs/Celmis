"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { FileCheck2Icon, GitBranchIcon, MessagesSquareIcon, PlusIcon, SearchIcon } from "lucide-react";

import { chatsApi, projectsApi, type ChatOut } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useQaRepos } from "@/lib/use-qa-repos";
import { useT } from "@/lib/i18n";
import { useFormatWhen } from "@/app/(app)/projects/_components/format-when";
import { useReturnFocus } from "@/app/(app)/projects/_components/return-focus";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { OnecCheckTab } from "@/components/onec-check/onec-check-tab";
import { Button, buttonVariants } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { QueryState } from "@/components/ui/query-state";
import { Select } from "@/components/ui/select";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { AskComposer } from "../projects/_components/ask-composer";
import { useRepoNames } from "../projects/_components/repo-names";

const ALL = "all";
const NO_PROJECT = "none";

export default function ChatsIndexPage() {
  const token = useToken();
  const t = useT();
  const router = useRouter();
  const repoLabel = useRepoNames();
  const repos = useQaRepos();
  // "Check a file" is the 1C file check; it is moving to Sessions, and stays
  // reachable from here until that page has it.
  const [onec, setOnec] = useState(false);
  const [newOpen, setNewOpen] = useState(false);
  const { remember, onCloseAutoFocus } = useReturnFocus();
  const formatDateTime = useFormatWhen();
  const [query, setQuery] = useState("");
  const [project, setProject] = useState(ALL);
  const searchRef = useRef<HTMLInputElement | null>(null);

  // All chats (across projects + single-repo)
  const chats = useQuery({
    queryKey: ["chats", "all"],
    queryFn: () => chatsApi.list(token!),
    enabled: !!token,
  });
  const projects = useQuery({
    queryKey: ["projects"],
    queryFn: () => projectsApi.list(token!),
    enabled: !!token,
  });
  const projectName = useMemo(
    () => new Map((projects.data ?? []).map((p) => [p.id, p.name])),
    [projects.data],
  );

  // `/` focuses the search field, the way every list page does.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return;
      const el = document.activeElement as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable)) return;
      e.preventDefault();
      searchRef.current?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const noRepos = !!token && !repos.isLoading && repos.options.length === 0;
  const filtering = query.trim() !== "" || project !== ALL;

  const titleOf = (c: ChatOut) => c.name || t("chats.untitledChat", { id: c.id.slice(0, 8) });
  const hrefOf = (c: ChatOut) =>
    c.project_id ? `/projects/${c.project_id}/chats/${c.id}` : `/chats/${c.id}`;
  const whereOf = (c: ChatOut) =>
    c.project_id
      ? projectName.get(c.project_id) ?? t("chats.projectBadge")
      : c.repo_slug ? repoLabel(c.repo_slug) : "—";

  const q = query.trim().toLowerCase();
  const matches = (c: ChatOut) => {
    if (project === NO_PROJECT && c.project_id) return false;
    if (project !== ALL && project !== NO_PROJECT && c.project_id !== project) return false;
    if (q && !`${titleOf(c)} ${whereOf(c)}`.toLowerCase().includes(q)) return false;
    return true;
  };
  // How many chats the filters leave, read out as the filters change (WCAG 4.1.3).
  const matchCount = filtering && chats.data ? chats.data.filter(matches).length : null;

  const projectOptions = [
    { value: ALL, label: t("chats.ask.allProjects") },
    ...(projects.data ?? []).map((p) => ({ value: p.id, label: p.name })),
    { value: NO_PROJECT, label: t("chats.ask.singleRepo") },
  ];

  return (
    <PageShell width="wide">
      <PageHeader
        title={t("chats.ask.title")}
        actions={
          <>
            <Button variant="outline" onClick={() => setOnec((v) => !v)} aria-pressed={onec}>
              <FileCheck2Icon aria-hidden />
              {onec ? t("chats.ask.backToChats") : t("onecCheck.tab")}
            </Button>
            {!noRepos && (
              <Button onClick={(e) => { remember(e.currentTarget); setNewOpen(true); }}>
                <PlusIcon aria-hidden />
                {t("chats.ask.newChat")}
              </Button>
            )}
          </>
        }
        tabs={<SectionTabs set="qa" />}
      />

      {onec ? (
        <OnecCheckTab />
      ) : (
        <>
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <div className="relative sm:w-72">
              <SearchIcon aria-hidden className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-[var(--color-muted-foreground)]" />
              <Input
                ref={searchRef}
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t("chats.ask.searchPlaceholder")}
                aria-label={t("chats.ask.searchLabel")}
                className="pl-9"
              />
            </div>
            <Label htmlFor="chats-project" className="sr-only">{t("chats.ask.projectFilter")}</Label>
            <Select
              id="chats-project"
              className="sm:w-56"
              value={project}
              onChange={setProject}
              options={projectOptions}
            />
          </div>
          <p role="status" className="sr-only">
            {matchCount != null ? t("chats.ask.matchCount", { count: matchCount }) : ""}
          </p>

          <QueryState
            query={chats}
            skeleton={6}
            empty={{
              icon: noRepos ? GitBranchIcon : MessagesSquareIcon,
              title: noRepos ? t("projects.noReposTitle") : t("chats.empty"),
              description: noRepos ? t("projects.noReposDescription") : t("chats.ask.emptyBody"),
              action: noRepos ? (
                <Link href="/repositories" className={buttonVariants({ variant: "outline" })}>
                  {t("projects.ask.addRepository")}
                </Link>
              ) : (
                <Button onClick={(e) => { remember(e.currentTarget); setNewOpen(true); }}>
                  <PlusIcon aria-hidden />
                  {t("chats.ask.newChat")}
                </Button>
              ),
            }}
          >
            {(data) => {
              const rows = data.filter(matches);
              if (rows.length === 0 && filtering) {
                return (
                  <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
                    <EmptyState
                      icon={SearchIcon}
                      title={t("chats.ask.noMatch")}
                      action={
                        <Button variant="outline" onClick={() => { setQuery(""); setProject(ALL); }}>
                          {t("chats.ask.clearFilters")}
                        </Button>
                      }
                    />
                  </div>
                );
              }
              return (
                <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
                  <Table>
                    <THead>
                      <TR>
                        <TH scope="col" className="px-4">{t("projects.ask.colTitle")}</TH>
                        <TH scope="col" className="hidden md:table-cell">{t("chats.ask.colWhere")}</TH>
                        <TH scope="col" className="hidden md:table-cell">{t("projects.ask.colMessages")}</TH>
                        <TH scope="col" className="hidden px-4 md:table-cell">{t("chats.ask.colLast")}</TH>
                      </TR>
                    </THead>
                    <TBody>
                      {rows.map((c) => (
                        <TR
                          key={c.id}
                          className="h-14 cursor-pointer md:h-12"
                          onClick={() => router.push(hrefOf(c))}
                        >
                          <TD className="px-4 align-middle">
                            <Link
                              href={hrefOf(c)}
                              onClick={(e) => e.stopPropagation()}
                              className="block truncate rounded-sm text-sm font-medium hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
                            >
                              {titleOf(c)}
                            </Link>
                            {/* Second line on a phone, where the columns are dropped. */}
                            <span className="block truncate text-xs text-[var(--color-muted-foreground)] md:hidden">
                              {whereOf(c)} · {t("chats.messagesCount", { count: c.messages_count })} · {formatDateTime(c.updated_at)}
                            </span>
                          </TD>
                          <TD className="hidden max-w-xs truncate align-middle md:table-cell">{whereOf(c)}</TD>
                          <TD className="hidden align-middle tabular-nums md:table-cell">{c.messages_count}</TD>
                          <TD className="hidden px-4 align-middle text-[var(--color-muted-foreground)] md:table-cell">
                            {formatDateTime(c.updated_at)}
                          </TD>
                        </TR>
                      ))}
                    </TBody>
                  </Table>
                </div>
              );
            }}
          </QueryState>
        </>
      )}

      <Dialog open={newOpen} onOpenChange={setNewOpen}>
        <DialogContent onCloseAutoFocus={onCloseAutoFocus}>
          <DialogHeader>
            <DialogTitle>{t("chats.ask.newChat")}</DialogTitle>
            <DialogDescription>{t("chats.ask.newChatBody")}</DialogDescription>
          </DialogHeader>
          <AskComposer
            projects={projects.data ?? []}
            repos={repos.options}
            repoLabel={repoLabel}
            heading={false}
          />
        </DialogContent>
      </Dialog>
    </PageShell>
  );
}
