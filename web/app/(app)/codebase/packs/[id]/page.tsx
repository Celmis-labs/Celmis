"use client";

/**
 * One knowledge pack: what it holds, its versions, and — for the people who
 * maintain it — who it is shared with and how often agents used it.
 *
 * A reader and a maintainer open the same URL and get different tabs, not
 * different pages. What each may do is the API's call (`can_maintain` comes
 * from it); the tabs only stop offering what would be refused. A pack that
 * does not exist and a pack the caller may not see are the same 404 and the
 * same screen here.
 */

import { use, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { UploadIcon } from "lucide-react";
import { toast } from "sonner";

import { ApiError, codebaseApi } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { AudienceBadge } from "@/components/codebase/audience";
import { BriefButton } from "@/components/codebase/brief-panel";
import { ContentTab } from "@/components/codebase/content-tab";
import { ItemViewer } from "@/components/codebase/item-viewer";
import { SharingTab } from "@/components/codebase/sharing-tab";
import { UploadVersionDialog } from "@/components/codebase/upload-version";
import { UsageTab } from "@/components/codebase/usage-tab";
import { VersionsTab } from "@/components/codebase/versions-tab";
import { PageHeader, PageShell, type PageHeaderMenuItem } from "@/components/page-shell";
import { Button } from "@/components/ui/button";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DetailRail, DetailRailSection } from "@/components/ui/detail-rail";
import { ErrorState } from "@/components/ui/error-state";
import { KeyValueList } from "@/components/ui/key-value";
import { NotFoundState } from "@/components/ui/not-found-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";

type Tab = "content" | "versions" | "sharing" | "usage";
const TABS: readonly Tab[] = ["content", "versions", "sharing", "usage"];

export default function PackPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const t = useT();
  const token = useToken();
  const router = useRouter();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const [tab, setTab] = useState<Tab>("content");
  const [uploading, setUploading] = useState(false);
  const [openItem, setOpenItem] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);

  // Deep links: `?tab=sharing`, and `?item=<id>` from a search hit. Read from
  // the location rather than useSearchParams (which would need a Suspense
  // boundary) and applied a tick later, outside the effect body.
  useEffect(() => {
    const search = new URLSearchParams(window.location.search);
    const wantedTab = search.get("tab");
    const wantedItem = search.get("item");
    if (!wantedTab && !wantedItem) return;
    const timer = setTimeout(() => {
      if (wantedTab && (TABS as readonly string[]).includes(wantedTab)) setTab(wantedTab as Tab);
      if (wantedItem) setOpenItem(wantedItem);
    }, 0);
    return () => clearTimeout(timer);
  }, []);

  const pack = useQuery({
    queryKey: ["codebase", "pack", id],
    queryFn: () => codebaseApi.get(token!, id),
    enabled: !!token,
    retry: false,
  });
  const data = pack.data;

  const remove = useMutation({
    mutationFn: () => codebaseApi.remove(token!, id),
    onSuccess: () => {
      qc.removeQueries({ queryKey: ["codebase", "pack", id] });
      qc.invalidateQueries({ queryKey: ["codebase", "packs"] });
      toast.success(t("codebase.pack.deleted"));
      router.push("/codebase");
    },
    onError: (e) => toast.error(t("codebase.pack.deleteFailed", { message: (e as Error).message })),
  });

  const download = async () => {
    if (!data?.current_version) return;
    const number = data.current_version.number;
    setDownloading(true);
    try {
      await codebaseApi.downloadArchive(token!, id, number, `${data.slug}-v${number}.zip`);
    } catch (e) {
      toast.error(t("codebase.versions.downloadFailed", { message: (e as Error).message }));
    } finally {
      setDownloading(false);
    }
  };

  const onDelete = async () => {
    if (!data) return;
    const ok = await confirm({
      title: t("codebase.pack.confirmDelete", { title: data.title }),
      description: t("codebase.pack.confirmDeleteDesc"),
      confirmLabel: t("common.delete"),
      danger: true,
    });
    if (ok) remove.mutate();
  };

  const missing = pack.error instanceof ApiError && pack.error.status === 404;
  const maintainer = data?.can_maintain === true;
  const tabs: Tab[] = maintainer ? ["content", "versions", "sharing", "usage"] : ["content", "versions"];
  const active: Tab = tabs.includes(tab) ? tab : "content";

  // Download and Delete are not next to the primary button: a destructive
  // command beside the one the page exists for is a misclick waiting.
  const overflow: PageHeaderMenuItem[] = data ? [
    ...(data.current_version
      ? [{ key: "download", label: t("codebase.pack.download"), onSelect: () => void download(), disabled: downloading }]
      : []),
    ...(maintainer
      ? [{ key: "delete", label: t("common.delete"), onSelect: () => void onDelete(), danger: true, disabled: remove.isPending }]
      : []),
  ] : [];

  const tabList = (
    <TabsList>
      {tabs.map((value) => (
        <TabsTrigger key={value} value={value}>
          {t(`codebase.pack.tab.${value}`)}
          {value === "content" && data && (
            <span className="ml-1.5 tabular-nums text-xs text-[var(--color-muted-foreground)]">{data.items.length}</span>
          )}
        </TabsTrigger>
      ))}
    </TabsList>
  );

  return (
    <PageShell width="wide">
      <Tabs value={active} onValueChange={(v) => setTab(v as Tab)} className="gap-6">
        <PageHeader
          variant="current"
          tour="page-codebase-pack"
          backHref="/codebase"
          backLabel={t("codebase.tab.packs")}
          identifier={data?.slug}
          title={data?.title ?? t("codebase.pack.title")}
          loading={pack.isPending && !missing}
          status={data && (
            <AudienceBadge audience={data.audience} teamCount={data.can_maintain ? data.teams.length : undefined} />
          )}
          description={data?.description || undefined}
          primary={maintainer ? (
            <Button onClick={() => setUploading(true)}>
              <UploadIcon />{t("codebase.upload.open")}
            </Button>
          ) : undefined}
          overflow={overflow}
          tabs={data && !missing ? tabList : undefined}
        />

        {missing ? (
          <NotFoundState object={t("codebase.pack.noun")} backHref="/codebase" backLabel={t("codebase.pack.back")} />
        ) : pack.isError ? (
          <ErrorState error={pack.error} onRetry={() => void pack.refetch()} retrying={pack.isFetching} />
        ) : !data ? (
          <div className="space-y-3" aria-busy="true">
            <Skeleton className="h-9 w-full" />
            <Skeleton className="h-9 w-full" />
            <Skeleton className="h-9 w-full" />
          </div>
        ) : (
          <div className="flex flex-col gap-6 lg:flex-row">
            <DetailRail className="lg:order-last">
              <DetailRailSection title={t("codebase.rail.about")}>
                {data.description && (
                  <p className="mb-3 text-sm leading-relaxed text-[var(--color-muted-foreground)]">{data.description}</p>
                )}
                <KeyValueList
                  items={[
                    { key: t("codebase.col.version"), value: data.current_version ? `v${data.current_version.number}` : t("codebase.card.noVersion"), mono: true },
                    { key: t("codebase.rail.files"), value: String(data.counts.files), mono: true },
                    { key: t("codebase.rail.skills"), value: String(data.counts.skills), mono: true },
                    { key: t("codebase.col.updated"), value: formatDate(data.updated_at), mono: true },
                    ...(data.created_by ? [{ key: t("codebase.rail.createdBy"), value: data.created_by }] : []),
                  ]}
                />
                {!maintainer && (
                  <p className="mt-3 text-xs text-[var(--color-muted-foreground)]">{t("codebase.pack.readOnly")}</p>
                )}
              </DetailRailSection>
              <DetailRailSection title={t("codebase.rail.agents")}>
                <BriefButton />
              </DetailRailSection>
            </DetailRail>

            <div className="min-w-0 flex-1">
              {active === "content" && (
                <ContentTab
                  pack={data}
                  onOpen={setOpenItem}
                  onUpload={maintainer ? () => setUploading(true) : undefined}
                />
              )}
              {active === "versions" && <VersionsTab pack={data} />}
              {active === "sharing" && maintainer && <SharingTab pack={data} />}
              {active === "usage" && maintainer && <UsageTab pack={data} />}
            </div>
          </div>
        )}
      </Tabs>

      {maintainer && <UploadVersionDialog packId={id} open={uploading} onOpenChange={setUploading} />}
      <ItemViewer packId={id} itemId={openItem} onClose={() => setOpenItem(null)} />
      {dialog}
    </PageShell>
  );
}
