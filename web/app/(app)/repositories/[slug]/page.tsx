"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { useSession } from "next-auth/react";
import {
  ArrowLeftIcon, CpuIcon, ExternalLinkIcon, FileTextIcon, FolderGit2Icon,
  TriangleAlertIcon, UsersIcon,
} from "lucide-react";

import { accessApi, repoVersionsApi, safeHttpUrl, unruledApi, type RepoOut } from "@/lib/api";
import { formatBytes } from "@/lib/codebase";
import { useI18n, useT } from "@/lib/i18n";
import { settingsHref } from "@/lib/review-settings-routes";
import { useToken } from "@/lib/use-token";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusPill } from "@/components/ui/status";
import { Switch } from "@/components/ui/switch";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { RepoFreshness } from "@/components/repo-freshness";
import { RepoVersionButton } from "@/components/repo-versions";
import { RepoWebhookControl } from "@/components/repo-webhook";
import { PageShell } from "@/components/page-shell";

import { BranchEditor } from "../_components/branch-editor";
import { DetailRail, KeyValueList } from "../_components/detail-rail";
import { ProgressLine } from "../_components/progress-line";
import { ProviderMark } from "../_components/provider-mark";
import { PullList } from "../_components/pull-list";
import {
  useAutoReview, useCheckFreshness, useIndexNow, useRebuildOwnership,
} from "../_components/repo-actions";
import { GenerateDocsDialog, RemoveDialog, type DocsTarget, type RemoveTarget } from "../_components/repo-dialogs";
import { RepoMenu, type RowAction } from "../_components/repo-menu";
import { agoLabel, checkedAt, formatWhen, hostLabel, indexView, isUpload, repoProblem, tabFor, tabsFor } from "../_components/repo-model";
import { autoReviewText } from "../_components/repo-table";
import { useRepoList } from "../_components/use-repo-list";

export default function RepositoryPage() {
  // useSearchParams needs a Suspense boundary above it to prerender.
  return (
    <Suspense fallback={null}>
      <RepositoryInner />
    </Suspense>
  );
}

function RepositoryInner() {
  const { t, locale } = useI18n();
  const token = useToken();
  const router = useRouter();
  const params = useParams<{ slug: string }>();
  const search = useSearchParams();
  const { data: session } = useSession();
  const canManage = useCanManageWorkspace();
  const slug = decodeURIComponent(params.slug);
  const { repos, indexing, refresh, startIndexing, stopIndexing } = useRepoList();

  const repo = repos.data?.find((r) => r.slug === slug);
  const tab = tabFor(search.get("tab"), repo);
  const tabs = tabsFor(repo);
  const setTab = (v: string) =>
    router.replace(`/repositories/${encodeURIComponent(slug)}${v === "overview" ? "" : `?tab=${v}`}`, { scroll: false });

  const [docsTarget, setDocsTarget] = useState<DocsTarget | null>(null);
  const [removeTarget, setRemoveTarget] = useState<RemoveTarget | null>(null);
  // Set by a branch change, cleared when the next index run starts: only then
  // does the local clone still hold the old branch.
  const [branchPending, setBranchPending] = useState(false);
  const marks = {
    onChange: refresh,
    onIndexStart: (s: string) => { setBranchPending(false); startIndexing(s); },
    onIndexEnd: stopIndexing,
  };
  const indexNow = useIndexNow(marks);
  const autoReview = useAutoReview();
  const ownership = useRebuildOwnership();
  const freshness = useCheckFreshness();

  const back = (
    <Link
      href="/repositories"
      className="inline-flex min-h-8 items-center gap-1 text-sm text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)] focus-visible:rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
    >
      <ArrowLeftIcon aria-hidden className="size-4" />
      {t("repositories.backToList")}
    </Link>
  );

  if (repos.isError) {
    return (
      <PageShell width="wide">
        {back}
        <Callout tone="danger">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>
              {t("common.loadError")}
              {repos.error instanceof Error && repos.error.message ? `: ${repos.error.message}` : ""}
            </span>
            <Button size="sm" variant="outline" onClick={() => repos.refetch()}>{t("common.retry")}</Button>
          </div>
        </Callout>
      </PageShell>
    );
  }

  if (repos.data === undefined) {
    return (
      <PageShell width="wide">
        {back}
        <div className="space-y-3">
          <Skeleton className="h-8 w-72" />
          <Skeleton className="h-9 w-96 max-w-full" />
        </div>
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
          <Skeleton className="h-64 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      </PageShell>
    );
  }

  if (!repo) {
    return (
      <PageShell width="wide">
        {back}
        <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
          <EmptyState
            icon={FolderGit2Icon}
            title={t("repositories.notFoundTitle")}
            description={t("repositories.notFoundBody")}
            action={<Button variant="outline" onClick={() => router.push("/repositories")}>{t("repositories.backToList")}</Button>}
          />
        </div>
      </PageShell>
    );
  }

  const busy = indexing.includes(repo.slug) || indexNow.isPending;
  const view = indexView(repo, busy);
  const problem = repoProblem(repo, busy);

  const onAction = (a: RowAction) => {
    switch (a) {
      case "index": indexNow.mutate(repo.slug); break;
      case "docs": setDocsTarget({ slugs: [repo.slug], label: repo.full_name }); break;
      case "branch":
      case "versions": setTab("branches"); break;
      case "pulls": setTab("pulls"); break;
      case "access": setTab("access"); break;
      case "webhook": setTab("webhook"); break;
      case "ownership": ownership.mutate(repo.slug); break;
      case "check": freshness.mutate(repo.slug); break;
      case "remove": setRemoveTarget({ slug: repo.slug, name: repo.full_name, purge: false }); break;
      case "purge": setRemoveTarget({ slug: repo.slug, name: repo.full_name, purge: true }); break;
    }
  };

  return (
    <PageShell width="wide" className="space-y-5">
      <header className="space-y-3">
        {back}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
            <ProviderMark provider={repo.provider} t={t} className="size-8 text-xs" />
            <h1 className="min-w-0 break-words text-2xl font-semibold tracking-tight">{repo.full_name}</h1>
            <StatusPill status={view.status} icon label={t(view.labelKey)} />
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {/* Index now is open to every member, as in the menu and the old page. */}
            <Button loading={busy} disabled={busy} onClick={() => indexNow.mutate(repo.slug)}
              title={t("repositories.indexNowTitle")}>
              <CpuIcon />
              {t("repositories.menuIndexNow")}
            </Button>
            <RepoMenu
              repo={repo}
              indexed={repo.indexed}
              busy={busy}
              canManage={canManage}
              isSuperadmin={Boolean(session?.isSuperadmin)}
              onAction={onAction}
              triggerClassName="border border-[var(--color-border-strong)]"
            />
          </div>
        </div>
      </header>

      <Tabs value={tab} onValueChange={setTab}>
        <div className="-mx-1 overflow-x-auto px-1 pb-1">
          <TabsList>
            <TabsTrigger value="overview">{t("repositories.tabOverview")}</TabsTrigger>
            <TabsTrigger value="branches">{t("repositories.tabBranches")}</TabsTrigger>
            {tabs.includes("pulls") && <TabsTrigger value="pulls">{t("repositories.tabPulls")}</TabsTrigger>}
            {tabs.includes("webhook") && <TabsTrigger value="webhook">{t("repositories.tabWebhook")}</TabsTrigger>}
            <TabsTrigger value="access">{t("repositories.tabAccess")}</TabsTrigger>
          </TabsList>
        </div>

        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
          <div className="order-2 min-w-0 lg:order-1">
            <TabsContent value="overview" className="space-y-4">
              <Section title={t("repositories.sectionIndex")} description={t("repositories.graphOnlyNote")}>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
                  <StatusPill status={view.status} icon label={t(view.labelKey)} />
                  {repo.indexed && !isUpload(repo) && <RepoFreshness repo={repo} token={token} />}
                </div>
                {busy && (
                  <ProgressLine
                    label={t("repositories.indexingProgress")}
                    hint={t("repositories.indexingDuration")}
                    className="mt-3"
                  />
                )}
                {problem && (
                  <Callout tone={problem.kind === "indexFailed" ? "danger" : "warning"} className="mt-3">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      <span className="inline-flex items-center gap-1.5 font-medium">
                        <TriangleAlertIcon aria-hidden className="size-3.5 shrink-0" />
                        {problem.kind === "indexFailed"
                          ? t("repositories.problemIndexFailed")
                          : t("freshness.couldNotCheck")}
                      </span>
                      {problem.detail && (
                        <span className="min-w-0 break-words font-mono text-2xs">{problem.detail}</span>
                      )}
                      {problem.kind === "unreachable" && (
                        <Link href="/connections" className="underline underline-offset-2">
                          {t("repositories.fixConnection")}
                        </Link>
                      )}
                    </div>
                  </Callout>
                )}
              </Section>

              <Section title={t("repositories.sectionDocs")} description={t("repositories.docsSectionBody")}>
                <Button
                  variant="outline"
                  data-tour="generate-vault"
                  disabled={!repo.indexed}
                  title={repo.indexed ? t("repositories.generateVaultTitle") : t("repositories.needsIndexFirst")}
                  onClick={() => setDocsTarget({ slugs: [repo.slug], label: repo.full_name })}
                >
                  <FileTextIcon />
                  {t("repositories.menuGenerateDocs")}
                </Button>
              </Section>

              <Section title={t("repositories.sectionAutoReview")} description={t("repositories.autoReviewBody")}>
                <div className="flex flex-wrap items-center gap-3">
                  <Switch
                    checked={repo.auto_review_enabled}
                    disabled={autoReview.isPending}
                    onCheckedChange={(v) => autoReview.mutate({ slug: repo.slug, enabled: v })}
                    aria-label={t("reviews.autoReviewFor", { repo: repo.full_name || repo.slug })}
                  />
                  <span className="text-sm">{autoReviewText(repo, t)}</span>
                  <Link href="/reviews" className="text-sm text-[var(--color-muted-foreground)] underline underline-offset-2 hover:text-[var(--color-foreground)]">
                    {t("repositories.autoReviewLink")}
                  </Link>
                </div>
              </Section>

              <Section title={t("repositories.sectionOwnership")} description={t("repositories.rebuildOwnershipTitle")}>
                <Button
                  variant="outline"
                  loading={ownership.isPending}
                  disabled={!repo.indexed}
                  title={repo.indexed ? undefined : t("repositories.needsIndexFirst")}
                  onClick={() => ownership.mutate(repo.slug)}
                >
                  <UsersIcon />
                  {t("repositories.menuOwnership")}
                </Button>
              </Section>
            </TabsContent>

            <TabsContent value="branches" className="space-y-4">
              {!isUpload(repo) && (
                <Section title={t("repositories.sectionBranch")} description={t("repositories.branchAddHint")}>
                  <BranchEditor
                    repo={repo}
                    onChange={() => { setBranchPending(true); return refresh(); }}
                    className="h-11 w-full max-w-xs rounded-lg border-[var(--color-input)] px-3 sm:h-9"
                  />
                  {branchPending && (
                    <p className="mt-2 text-xs text-[var(--color-muted-foreground)]">
                      {t("repositories.branchReindexHint")}
                    </p>
                  )}
                </Section>
              )}
              {!isUpload(repo) && repo.target_branches != null && (
                <Section title={t("repositories.sectionTargets")} description={t("repositories.targetsBody")}>
                  <p className="font-mono text-xs">
                    {repo.target_branches.length === 0
                      ? t("reviews.targetsAll")
                      : repo.target_branches.join(", ")}
                  </p>
                  <Link
                    href={settingsHref({ repo: repo.slug })}
                    className="mt-2 inline-block text-sm underline underline-offset-2"
                  >
                    {t("reviews.targetsEdit")}
                  </Link>
                </Section>
              )}
              {isUpload(repo) && (
                <Section title={t("repositories.sectionVersions")} description={t("repositories.versionsBody")}>
                  <VersionsList repo={repo} canUpload={Boolean(session?.isSuperadmin)} onDone={refresh} />
                </Section>
              )}
            </TabsContent>

            {tabs.includes("pulls") && (
              <TabsContent value="pulls">
                <PullList slug={repo.slug} repo={repo} />
              </TabsContent>
            )}

            {tabs.includes("webhook") && (
              <TabsContent value="webhook" className="space-y-4">
                <Section title={t("repositories.sectionWebhook")} description={t("repositories.webhookBody")}>
                  <div className="flex flex-wrap items-center gap-2 text-sm text-[var(--color-muted-foreground)]">
                    <RepoWebhookControl repo={repo} />
                  </div>
                  {repo.webhook?.last_delivery && (
                    <p className="mt-3 text-xs text-[var(--color-muted-foreground)]">
                      {t("repoWebhook.lastDelivery", {
                        value: Object.values(repo.webhook.last_delivery)
                          .filter((v) => v !== null && v !== undefined && v !== "").join(" · "),
                      })}
                    </p>
                  )}
                </Section>
              </TabsContent>
            )}

            <TabsContent value="access" className="space-y-4">
              <AccessTab repo={repo} canManage={canManage} />
            </TabsContent>
          </div>

          <div className="order-1 lg:order-2">
            <DetailRail title={t("repositories.detailsTitle")}>
              <KeyValueList
                items={[
                  { key: t("repositories.railHost"), value: hostLabel(repo.provider, t) },
                  { key: t("repositories.colBranch"), value: repo.branch || t("repositories.branchDefault"), mono: true },
                  {
                    key: t("repositories.railIndexed"),
                    value: <span title={repo.last_indexed_at ? formatWhen(repo.last_indexed_at, locale) : undefined}>
                      {agoLabel(repo.last_indexed_at, t) ?? "—"}
                    </span>,
                  },
                  ...(repo.last_indexed_sha
                    ? [{ key: t("repositories.railRevision"), value: repo.last_indexed_sha.slice(0, 7), mono: true }]
                    : []),
                  ...(isUpload(repo) ? [] : [
                    { key: t("repositories.colChecked"), value: agoLabel(checkedAt(repo), t) ?? "—" },
                  ]),
                  { key: t("repositories.colAutoReview"), value: autoReviewText(repo, t) },
                ]}
              />
              <div className="space-y-1.5 border-t border-[var(--color-border)] pt-4 text-sm">
                <p className="text-xs text-[var(--color-muted-foreground)]">{t("repositories.railLinks")}</p>
                <ul className="space-y-1">
                  {/* min-h-6: stacked links one line apart are each a 24px target. */}
                  <li><Link className="inline-flex min-h-6 items-center underline-offset-2 hover:underline" href="/dependencies">{t("nav.dependencies")}</Link></li>
                  <li><Link className="inline-flex min-h-6 items-center underline-offset-2 hover:underline" href="/docs">{t("docs.title")}</Link></li>
                  <li><Link className="inline-flex min-h-6 items-center underline-offset-2 hover:underline" href="/issues">{t("repositories.railIssues")}</Link></li>
                  {!isUpload(repo) && (
                    <li>
                      <a
                        href={safeHttpUrl(repo.url)}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex min-h-6 items-center gap-1 underline-offset-2 hover:underline"
                      >
                        {t("repositories.openOnHost", { host: hostLabel(repo.provider, t) })}
                        <ExternalLinkIcon aria-hidden className="size-3" />
                      </a>
                    </li>
                  )}
                </ul>
              </div>
            </DetailRail>
          </div>
        </div>
      </Tabs>

      <GenerateDocsDialog target={docsTarget} onClose={() => setDocsTarget(null)} />
      <RemoveDialog
        target={removeTarget}
        onClose={() => setRemoveTarget(null)}
        onChange={() => { router.replace("/repositories"); return refresh(); }}
      />
    </PageShell>
  );
}

function Section({
  title, description, children,
}: { title: string; description?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-4 sm:p-5">
      <h2 className="text-base font-semibold">{title}</h2>
      {description && (
        <p className="mt-1 max-w-prose text-sm text-[var(--color-muted-foreground)]">{description}</p>
      )}
      <div className="mt-4">{children}</div>
    </section>
  );
}

/** What an uploaded repository has had: the current version and the history,
 *  or a line saying nothing is recorded. Superadmins get the upload button. */
function VersionsList({
  repo, canUpload, onDone,
}: { repo: RepoOut; canUpload: boolean; onDone: () => void }) {
  const { t, locale } = useI18n();
  const token = useToken();
  const versions = useQuery({
    queryKey: ["repo-versions", repo.slug],
    queryFn: () => repoVersionsApi.list(token!, repo.slug),
    enabled: !!token,
  });
  const history = versions.data?.history ?? [];
  return (
    <div className="space-y-3">
      {versions.isPending ? (
        <Skeleton className="h-10 w-full" />
      ) : versions.isError ? (
        <p className="text-sm text-[var(--color-muted-foreground)]">{t("common.loadError")}</p>
      ) : history.length === 0 ? (
        <p className="text-sm text-[var(--color-muted-foreground)]">
          {repo.upload_version != null
            ? `v${repo.upload_version}${repo.uploaded_at ? ` · ${formatWhen(repo.uploaded_at, locale)}` : ""}`
            : t("repoVersions.none")}
        </p>
      ) : (
        <ul className="space-y-1.5" aria-label={t("repoVersions.history")}>
          {history.map((v) => (
            <li key={v.version} className="flex flex-wrap items-baseline gap-x-2 text-sm">
              <span className="font-medium">v{v.version}</span>
              <span>{formatWhen(v.uploaded_at, locale)}</span>
              {v.uploaded_by && <span className="text-[var(--color-muted-foreground)]">{v.uploaded_by}</span>}
              <span className="text-xs text-[var(--color-muted-foreground)]">
                {v.filename} · {t("repoVersions.fileCount", { n: v.files })} · {formatBytes(v.size)}
              </span>
            </li>
          ))}
        </ul>
      )}
      {canUpload && <RepoVersionButton repo={repo} onDone={onDone} />}
    </div>
  );
}

/** Who can open this repository. Only a workspace admin can read the rules (the
 *  endpoints refuse everyone else), so anybody else is told who to ask. */
function AccessTab({ repo, canManage }: { repo: RepoOut; canManage: boolean | undefined }) {
  const t = useT();
  const token = useToken();
  const unruled = useQuery({
    queryKey: ["access", "unruled"],
    queryFn: () => unruledApi.list(token!),
    enabled: !!token && canManage === true,
    retry: false,
  });
  const rules = useQuery({
    queryKey: ["access", "rules", repo.slug],
    queryFn: () => accessApi.listRules(token!, { repo_slug: repo.slug }),
    enabled: !!token && canManage === true,
    retry: false,
  });
  const adminsOnly = !!unruled.data?.repos.includes(repo.slug);
  return (
    <Section title={t("repositories.sectionAccess")} description={t("repositories.accessBody")}>
      {canManage !== true ? (
        <Callout tone="info">{t("repositories.accessAskAdmin")}</Callout>
      ) : rules.isPending && unruled.isPending ? (
        <Skeleton className="h-16 w-full" />
      ) : (
        <div className="space-y-3">
          {adminsOnly && (
            <Callout tone="info">{t("repositories.adminsOnlyHint")}</Callout>
          )}
          {(rules.data?.length ?? 0) > 0 && (
            <div className="overflow-hidden rounded-lg border border-[var(--color-border)]">
              <Table>
                <THead>
                  <TR>
                    <TH>{t("repositories.accessTeam")}</TH>
                    <TH>{t("repositories.accessVisibility")}</TH>
                  </TR>
                </THead>
                <TBody>
                  {rules.data!.map((r) => (
                    <TR key={r.id}>
                      <TD className="align-middle">{r.team_name ?? r.team_id}</TD>
                      <TD className="align-middle font-mono text-xs">{r.visibility}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </div>
          )}
          <Link href="/admin/access" className="inline-block text-sm underline underline-offset-2">
            {t("repositories.accessManage")}
          </Link>
        </div>
      )}
    </Section>
  );
}
