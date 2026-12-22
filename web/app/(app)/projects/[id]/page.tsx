"use client";

import { use, useState, useSyncExternalStore } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useSession } from "next-auth/react";
import {
  ChevronLeftIcon, FolderTreeIcon, GitBranchIcon, MessagesSquareIcon,
  MoreHorizontalIcon, PlusIcon, TrashIcon,
} from "lucide-react";
import { toast } from "sonner";

import { ApiError, chatsApi, projectsApi, type ChatOut, type ProjectOut } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useQaRepos, type QaRepoOption } from "@/lib/use-qa-repos";
import { useT } from "@/lib/i18n";
import { useFormatWhen } from "../_components/format-when";
import { PageHeader, PageShell } from "@/components/page-shell";
import { ProjectFileScope } from "@/components/project-file-scope";
import { ProjectMcpTokens } from "@/components/project-mcp-tokens";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { withReturnFocus } from "../_components/return-focus";
import {
  Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton, SkeletonRows } from "@/components/ui/skeleton";
import { StatusPill } from "@/components/ui/status";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AskComposer } from "../_components/ask-composer";
import { useRepoNames } from "../_components/repo-names";

export default function ProjectDetailPage({
  params,
}: { params: Promise<{ id: string }> }) {
  // React 19 / Next.js 16: params are async and must be unwrapped.
  const { id } = use(params);
  const token = useToken();
  const qc = useQueryClient();
  const router = useRouter();
  const t = useT();
  const { confirm: confirmRaw, dialog } = useConfirm();
  const confirm = withReturnFocus(confirmRaw);
  const { data: session } = useSession();
  const isSuperadmin = Boolean(session?.isSuperadmin);
  const repoLabel = useRepoNames();
  const [tab, setTab] = useState("chats");
  // The file scope is drawn once: in its own column from 768px, under the name below.
  const wide = useSyncExternalStore(
    (cb) => {
      const m = window.matchMedia("(min-width: 768px)");
      m.addEventListener("change", cb);
      return () => m.removeEventListener("change", cb);
    },
    () => window.matchMedia("(min-width: 768px)").matches,
    () => true,
  );

  const project = useQuery({
    queryKey: ["projects", id],
    queryFn: () => projectsApi.get(token!, id),
    enabled: !!token,
    retry: (count, e) => !(e instanceof ApiError && (e.status === 404 || e.status === 403)) && count < 2,
  });
  const chats = useQuery({
    queryKey: ["chats", { project_id: id }],
    queryFn: () => chatsApi.list(token!, { project_id: id }),
    enabled: !!token,
  });
  // All workspace repos and whether each has generated documentation.
  const repos = useQaRepos();

  const newChatMut = useMutation({
    mutationFn: () => chatsApi.create(token!, { project_id: id, name: null }),
    onSuccess: (chat) => {
      router.push(`/projects/${id}/chats/${chat.id}`);
    },
    onError: (e) =>
      toast.error(t("projects.detail.failed", { error: e instanceof Error ? e.message : String(e) })),
  });

  const addRepoMut = useMutation({
    mutationFn: ({ repo_slug, role }: { repo_slug: string; role?: string }) =>
      projectsApi.addRepo(token!, id, { repo_slug, role: role || null }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["projects", id] });
      toast.success(t("projects.detail.repoAdded"));
    },
    onError: (e) =>
      toast.error(t("projects.detail.failed", { error: e instanceof Error ? e.message : String(e) })),
  });

  const removeRepoMut = useMutation({
    mutationFn: (slug: string) => projectsApi.removeRepo(token!, id, slug),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["projects", id] });
      toast.success(t("projects.detail.repoRemoved"));
    },
    onError: (e) =>
      toast.error(t("projects.detail.failed", { error: e instanceof Error ? e.message : String(e) })),
  });

  const deleteChatMut = useMutation({
    mutationFn: (chatId: string) => chatsApi.delete(token!, chatId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["chats", { project_id: id }] });
      toast.success(t("projects.detail.chatDeleted"));
    },
    onError: (e) =>
      toast.error(t("projects.detail.failed", { error: e instanceof Error ? e.message : String(e) })),
  });

  const deleteProjectMut = useMutation({
    mutationFn: () => projectsApi.delete(token!, id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["projects"] });
      toast.success(t("projects.toastDeleted"));
      router.push("/projects");
    },
    onError: (e) =>
      toast.error(t("projects.toastDeleteFailed", { error: e instanceof Error ? e.message : String(e) })),
  });

  const back = (
    <Link
      href="/projects"
      className="mb-2 inline-flex min-h-11 items-center gap-1 rounded-sm text-sm text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:min-h-0"
    >
      <ChevronLeftIcon aria-hidden className="size-4" />
      {t("projects.detail.backToProjects")}
    </Link>
  );

  if (project.isError) {
    const missing = project.error instanceof ApiError && (project.error.status === 404 || project.error.status === 403);
    return (
      <PageShell width="wide">
        {back}
        {missing ? (
          <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
            <EmptyState
              icon={FolderTreeIcon}
              title={t("projects.ask.notFoundTitle")}
              description={t("projects.ask.notFoundBody")}
              action={
                <Link href="/projects" className={buttonVariants({ variant: "outline" })}>
                  {t("projects.ask.toProjects")}
                </Link>
              }
            />
          </div>
        ) : (
          <Callout tone="danger">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>{t("common.loadError")}: {(project.error as Error).message}</span>
              <Button size="sm" variant="outline" onClick={() => project.refetch()}>{t("common.retry")}</Button>
            </div>
          </Callout>
        )}
      </PageShell>
    );
  }

  if (!project.data) {
    return (
      <PageShell width="wide">
        {back}
        <Skeleton className="h-8 w-64" />
        <SkeletonRows rows={4} />
      </PageShell>
    );
  }

  const p = project.data;
  const usedRepoSlugs = new Set(p.repos.map((r) => r.repo_slug));
  const availableForAdd = repos.options.filter((r) => !usedRepoSlugs.has(r.slug));
  // Undefined while the repo lists load: only an explicit `false` flags "no documentation".
  const docsBySlug = new Map(repos.options.map((r) => [r.slug, r.hasVault]));
  const docsKnown = p.repos.filter((r) => docsBySlug.has(r.repo_slug));
  const docsReady = docsKnown.filter((r) => docsBySlug.get(r.repo_slug)).length;
  const chatCount = chats.data?.length ?? p.chats_count;

  const confirmDeleteChat = async (c: ChatOut) => {
    const ok = await confirm({
      title: t("projects.detail.deleteChatConfirm"),
      confirmLabel: t("common.delete"),
      danger: true,
    });
    if (ok) deleteChatMut.mutate(c.id);
  };

  return (
    <PageShell width="wide">
      <div>
        {back}
        <PageHeader
          title={p.name}
          description={p.description}
          actions={
            <>
              <Button
                onClick={() => newChatMut.mutate()}
                disabled={p.repos.length === 0}
                loading={newChatMut.isPending}
              >
                <PlusIcon aria-hidden />
                {t("projects.detail.newChat")}
              </Button>
              <DropdownMenu modal={false}>
                <DropdownMenuTrigger asChild>
                  <Button variant="outline" size="icon" aria-label={t("projects.ask.projectActions")}>
                    <MoreHorizontalIcon aria-hidden />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem
                    className="gap-2 text-[var(--color-destructive)] focus:text-[var(--color-destructive)]"
                    onSelect={async () => {
                      const ok = await confirm({
                        title: t("projects.confirmDelete", { name: p.name }),
                        confirmLabel: t("common.delete"),
                        danger: true,
                      });
                      if (ok) deleteProjectMut.mutate();
                    }}
                  >
                    <TrashIcon aria-hidden className="size-4" />
                    {t("projects.ask.deleteProject")}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </>
          }
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_280px]">
        {/* Under the header on a phone, to the right on a desktop. */}
        <aside className="space-y-3 lg:order-last" aria-label={t("projects.ask.railLabel")}>
          <ProjectRail
            project={p}
            docsReady={docsReady}
            docsKnown={docsKnown.length}
            showEditorAccess={isSuperadmin}
          />
        </aside>

        <div className="min-w-0 space-y-6">
          <Tabs value={tab} onValueChange={setTab}>
            <TabsList>
              <TabsTrigger value="chats">{t("projects.ask.tabChats", { count: chatCount })}</TabsTrigger>
              <TabsTrigger value="repos">{t("projects.ask.tabRepos", { count: p.repos.length })}</TabsTrigger>
            </TabsList>

            <TabsContent value="chats">
              {chats.isError ? (
                <Callout tone="danger">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span>{t("common.loadError")}</span>
                    <Button size="sm" variant="outline" onClick={() => chats.refetch()}>{t("common.retry")}</Button>
                  </div>
                </Callout>
              ) : !chats.data ? (
                <SkeletonRows rows={4} />
              ) : chats.data.length === 0 ? (
                <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-4 sm:p-6">
                  {p.repos.length === 0 ? (
                    <EmptyState
                      icon={GitBranchIcon}
                      title={t("projects.detail.noRepos")}
                      action={
                        <Button variant="outline" onClick={() => setTab("repos")}>
                          {t("projects.ask.addRepository")}
                        </Button>
                      }
                    />
                  ) : (
                    <div className="mx-auto max-w-xl space-y-3 text-center">
                      <MessagesSquareIcon aria-hidden className="mx-auto size-5 text-[var(--color-muted-foreground)]" />
                      <p className="text-sm font-semibold">{t("projects.ask.noChatsTitle")}</p>
                      <p className="text-sm text-[var(--color-muted-foreground)]">
                        {t("projects.ask.noChatsBody", { count: p.repos.length })}
                      </p>
                      <div className="text-left">
                        <AskComposer
                          projects={[p]}
                          repos={repos.options}
                          repoLabel={repoLabel}
                          initialScope={{ kind: "project", id }}
                          scopeLocked
                          heading={false}
                        />
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <ChatsTable chats={chats.data} projectId={id} onDelete={confirmDeleteChat} />
              )}
            </TabsContent>

            <TabsContent value="repos">
              <div className="space-y-3">
                <div className="flex justify-end">
                  <AddRepoDialog
                    availableRepos={availableForAdd}
                    repoLabel={repoLabel}
                    onAdd={(repo_slug, role) => addRepoMut.mutate({ repo_slug, role })}
                  />
                </div>
                {p.repos.length === 0 ? (
                  <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
                    <EmptyState
                      icon={GitBranchIcon}
                      title={t("projects.detail.noRepos")}
                      description={t("projects.ask.noReposBody")}
                    />
                  </div>
                ) : (
                  <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
                    <Table>
                      <THead>
                        <TR>
                          <TH scope="col" className="px-4">{t("projects.ask.colRepository")}</TH>
                          <TH scope="col" className="hidden md:table-cell">{t("projects.ask.colDocs")}</TH>
                          <TH scope="col" className="hidden md:table-cell">{t("projects.ask.colScope")}</TH>
                          <TH scope="col" className="w-12 px-4"><span className="sr-only">{t("projects.ask.rowActions")}</span></TH>
                        </TR>
                      </THead>
                      <TBody>
                        {p.repos.map((r) => {
                          const hasDocs = docsBySlug.get(r.repo_slug);
                          return (
                            <TR key={r.repo_slug}>
                              <TD className="px-4 align-middle">
                                <span className="block truncate text-sm font-medium">{repoLabel(r.repo_slug)}</span>
                                {r.role && (
                                  <span className="block truncate text-xs text-[var(--color-muted-foreground)]">{r.role}</span>
                                )}
                                {/* Phone: the dropped columns become the second line. */}
                                <span className="mt-1 flex flex-wrap items-center gap-2 md:hidden">
                                  <DocsCell hasDocs={hasDocs} />
                                </span>
                                {!wide && (
                                  <div className="mt-1">
                                    <ProjectFileScope projectId={id} repo={r} canEdit={isSuperadmin} />
                                  </div>
                                )}
                              </TD>
                              <TD className="hidden align-middle md:table-cell">
                                <DocsCell hasDocs={hasDocs} />
                              </TD>
                              <TD className="hidden align-middle md:table-cell">
                                {wide && <ProjectFileScope projectId={id} repo={r} canEdit={isSuperadmin} />}
                              </TD>
                              <TD className="px-4 text-right align-middle">
                                <DropdownMenu modal={false}>
                                  <DropdownMenuTrigger asChild>
                                    <Button
                                      variant="ghost"
                                      size="icon-sm"
                                      aria-label={t("projects.ask.rowActionsFor", { name: repoLabel(r.repo_slug) })}
                                    >
                                      <MoreHorizontalIcon aria-hidden />
                                    </Button>
                                  </DropdownMenuTrigger>
                                  <DropdownMenuContent align="end">
                                    <DropdownMenuItem
                                      className="gap-2 text-[var(--color-destructive)] focus:text-[var(--color-destructive)]"
                                      onSelect={async () => {
                                        const ok = await confirm({
                                          title: t("projects.detail.removeRepoConfirm", { slug: repoLabel(r.repo_slug) }),
                                          confirmLabel: t("common.remove"),
                                          danger: true,
                                        });
                                        if (ok) removeRepoMut.mutate(r.repo_slug);
                                      }}
                                    >
                                      <TrashIcon aria-hidden className="size-4" />
                                      {t("common.remove")}
                                    </DropdownMenuItem>
                                  </DropdownMenuContent>
                                </DropdownMenu>
                              </TD>
                            </TR>
                          );
                        })}
                      </TBody>
                    </Table>
                  </div>
                )}
              </div>
            </TabsContent>
          </Tabs>

          {isSuperadmin && (
            // scroll-mt: the rail's link jumps here; the sticky top bar must not cover it.
            <section id="editor-access" aria-label={t("projects.ask.editorAccess")} className="scroll-mt-16">
              <ProjectMcpTokens projectId={id} />
            </section>
          )}
        </div>
      </div>
      {dialog}
    </PageShell>
  );
}

/** Documentation state of one repository, with the way to fix a missing one. */
function DocsCell({ hasDocs }: { hasDocs: boolean | undefined }) {
  const t = useT();
  if (hasDocs === undefined) return <span className="text-[var(--color-muted-foreground)]">—</span>;
  if (hasDocs) return <StatusPill status="success" label={t("projects.ask.docsReady")} />;
  return (
    <span className="flex flex-wrap items-center gap-2">
      <StatusPill status="partial" label={t("projects.ask.noDocs")} />
      <Link href="/repositories" className="text-xs font-medium text-[var(--color-primary)] underline underline-offset-2">
        {t("projects.ask.generateDocs")}
      </Link>
    </span>
  );
}

// Page-local until the shared DetailRail and KeyValueList (F2) land; replace then.
function ProjectRail({
  project, docsReady, docsKnown, showEditorAccess,
}: { project: ProjectOut; docsReady: number; docsKnown: number; showEditorAccess: boolean }) {
  const t = useT();
  const formatDateTime = useFormatWhen();
  const rows: Array<[string, React.ReactNode]> = [
    [t("projects.ask.railRepos"), project.repos.length],
    [t("projects.ask.railDocs"), docsKnown === project.repos.length ? `${docsReady}/${project.repos.length}` : "—"],
    [t("projects.ask.railChats"), project.chats_count],
    [t("projects.ask.railCreated"), formatDateTime(project.created_at)],
  ];
  // The link sits after the list, not in it: a <dl> holds only term and value pairs.
  return (
    <div className="divide-y divide-[var(--color-border)] rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] text-sm">
      <dl className="divide-y divide-[var(--color-border)]">
        {rows.map(([k, v]) => (
          <div key={k} className="flex items-center justify-between gap-3 px-4 py-2.5">
            <dt className="text-[var(--color-muted-foreground)]">{k}</dt>
            <dd className="text-right tabular-nums">{v}</dd>
          </div>
        ))}
      </dl>
      {showEditorAccess && (
        <div className="px-4 py-2.5">
          <a href="#editor-access" className="font-medium text-[var(--color-primary)] underline underline-offset-2">
            {t("projects.ask.editorAccess")}
          </a>
        </div>
      )}
    </div>
  );
}

function ChatsTable({
  chats, projectId, onDelete,
}: { chats: ChatOut[]; projectId: string; onDelete: (c: ChatOut) => void }) {
  const t = useT();
  const formatDateTime = useFormatWhen();
  const router = useRouter();
  return (
    <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
      <Table>
        <THead>
          <TR>
            <TH scope="col" className="px-4">{t("projects.ask.colTitle")}</TH>
            <TH scope="col" className="hidden md:table-cell">{t("projects.ask.colMessages")}</TH>
            <TH scope="col" className="hidden md:table-cell">{t("projects.ask.colWhen")}</TH>
            <TH scope="col" className="w-12 px-4"><span className="sr-only">{t("projects.ask.rowActions")}</span></TH>
          </TR>
        </THead>
        <TBody>
          {chats.map((c) => {
            const title = c.name || t("projects.detail.chatNameFallback", { id: c.id.slice(0, 8) });
            return (
              <TR
                key={c.id}
                className="h-14 cursor-pointer md:h-12"
                onClick={() => router.push(`/projects/${projectId}/chats/${c.id}`)}
              >
                <TD className="px-4 align-middle">
                  <Link
                    href={`/projects/${projectId}/chats/${c.id}`}
                    onClick={(e) => e.stopPropagation()}
                    className="block truncate rounded-sm text-sm font-medium hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
                  >
                    {title}
                  </Link>
                  <span className="block truncate text-xs text-[var(--color-muted-foreground)] md:hidden">
                    {t("projects.detail.chatMeta", { count: c.messages_count, date: formatDateTime(c.updated_at) })}
                  </span>
                </TD>
                <TD className="hidden align-middle tabular-nums md:table-cell">{c.messages_count}</TD>
                <TD className="hidden align-middle text-[var(--color-muted-foreground)] md:table-cell">
                  {formatDateTime(c.updated_at)}
                </TD>
                <TD className="px-4 text-right align-middle" onClick={(e) => e.stopPropagation()}>
                  <DropdownMenu modal={false}>
                    <DropdownMenuTrigger asChild>
                      <Button variant="ghost" size="icon-sm" aria-label={t("projects.ask.rowActionsFor", { name: title })}>
                        <MoreHorizontalIcon aria-hidden />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem
                        className="gap-2 text-[var(--color-destructive)] focus:text-[var(--color-destructive)]"
                        onSelect={() => onDelete(c)}
                      >
                        <TrashIcon aria-hidden className="size-4" />
                        {t("common.delete")}
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </TD>
              </TR>
            );
          })}
        </TBody>
      </Table>
    </div>
  );
}

function AddRepoDialog({
  availableRepos, repoLabel, onAdd,
}: {
  availableRepos: QaRepoOption[];
  repoLabel: (slug: string) => string;
  onAdd: (slug: string, role?: string) => void;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [slug, setSlug] = useState("");
  const [role, setRole] = useState("");

  // Pick from the real workspace list instead of typing a slug blind.
  const options = availableRepos.map((r) => ({
    value: r.slug,
    label: repoLabel(r.slug),
    hint: r.hasVault ? undefined : t("projects.ask.noDocsShort"),
  }));
  const picked = availableRepos.find((r) => r.slug === slug);

  const handleAdd = () => {
    if (!slug) return;
    onAdd(slug, role.trim() || undefined);
    setSlug("");
    setRole("");
    setOpen(false);
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline">
          <PlusIcon aria-hidden />
          {t("projects.ask.addRepository")}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("projects.detail.addRepoTitle")}</DialogTitle>
        </DialogHeader>
        <div className="space-y-3">
          <div className="space-y-1">
            <Label htmlFor="add-repo-slug">{t("projects.ask.repositoryLabel")}</Label>
            {options.length === 0 ? (
              <p className="text-sm text-[var(--color-muted-foreground)]">
                {t("projects.detail.noReposToAdd")}{" "}
                <Link href="/repositories" className="text-[var(--color-primary)] underline underline-offset-2">
                  {t("projects.noReposCta")}
                </Link>
              </p>
            ) : (
              <Select
                id="add-repo-slug"
                className="w-full"
                value={slug}
                onChange={setSlug}
                options={options}
                placeholder={t("projects.detail.selectRepoPlaceholder")}
              />
            )}
            {picked && !picked.hasVault && (
              <p className="text-xs text-[var(--color-muted-foreground)]">
                {t("projects.ask.noDocsPicked")}{" "}
                <Link href="/repositories" className="text-[var(--color-primary)] underline underline-offset-2">
                  {t("projects.ask.generateDocs")}
                </Link>
              </p>
            )}
          </div>
          <div className="space-y-1">
            <Label htmlFor="add-repo-role">{t("projects.detail.roleLabel")}</Label>
            <Input
              id="add-repo-role"
              placeholder="frontend / backend / shared"
              value={role}
              onChange={(e) => setRole(e.target.value)}
            />
          </div>
        </div>
        <DialogFooter>
          <Button onClick={handleAdd} disabled={!slug}>{t("projects.detail.add")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
