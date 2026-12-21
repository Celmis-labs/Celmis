"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ShieldOffIcon } from "lucide-react";
import { api, type ConnectionStatus } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryState } from "@/components/ui/query-state";
import { Skeleton } from "@/components/ui/skeleton";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { JiraConnectionCard } from "@/components/jira-connection-card";
import { WebhookPanel } from "@/components/webhook-setup";

import { CodeHostRow, type CodeHost } from "./_components/code-host-row";
import { ProviderGroup } from "./_components/provider-row";
import { SidePanel } from "./_components/side-panel";

const CODE_HOSTS: CodeHost[] = ["github", "gitlab", "bitbucket"];
const HOST_NAME: Record<CodeHost, string> = {
  github: "GitHub",
  gitlab: "GitLab",
  bitbucket: "Bitbucket",
};

export default function ConnectionsPage() {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  // Owner / admin of the active workspace only (`require_workspace_admin` on
  // every save, verify and delete): anybody else is told so instead of being
  // handed forms whose every button is a 403. `undefined` = still loading.
  const canManage = useCanManageWorkspace();
  const conns = useQuery({
    queryKey: ["connections"],
    queryFn: () => api<ConnectionStatus[]>("/api/connections", { token }),
    enabled: !!token && canManage === true,
  });
  // One host's webhook setup at a time.
  const [webhookHost, setWebhookHost] = useState<CodeHost | null>(null);

  const byProvider = (p: CodeHost | "jira"): ConnectionStatus | undefined =>
    conns.data?.find((c) => c.provider === p);

  const header = (
    <PageHeader
      tour="page-connections"
      variant="current"
      title={t("connections.title")}
      description={t("connections.pageIntro")}
      tabs={<SectionTabs set="settings" />}
    />
  );

  // Membership still loading (or failed to load): draw no provider as "not
  // connected" — the connections query is off, so that would be a wrong answer.
  if (canManage === undefined) {
    return (
      <PageShell width="wide">
        {header}
        <Skeleton className="h-40 w-full" />
      </PageShell>
    );
  }

  if (canManage === false) {
    return (
      <PageShell width="wide">
        {header}
        <EmptyState
          icon={ShieldOffIcon}
          title={t("connections.forbiddenTitle")}
          description={t("connections.forbiddenDesc")}
        />
      </PageShell>
    );
  }

  const onUpdated = () => qc.invalidateQueries({ queryKey: ["connections"] });
  // With no code host connected yet, the first Connect is the page's one
  // accent-filled button; once one is connected the page has none.
  const anyHostConnected = CODE_HOSTS.some((p) => byProvider(p)?.connected);
  const primaryHost: CodeHost | null =
    conns.data && !anyHostConnected ? CODE_HOSTS[0] : null;

  return (
    <PageShell width="wide">
      {header}

      <QueryState query={conns} skeleton={4}>
        {() => (
          <>
            <ProviderGroup title={t("connections.groupCodeHosts")}>
              {CODE_HOSTS.map((p) => (
                <CodeHostRow
                  key={p}
                  provider={p}
                  current={byProvider(p)}
                  primary={primaryHost === p}
                  onUpdated={onUpdated}
                  onSetUpWebhook={setWebhookHost}
                />
              ))}
            </ProviderGroup>

            <ProviderGroup title={t("connections.groupTrackers")}>
              <JiraConnectionCard
                current={byProvider("jira")}
                bitbucket={byProvider("bitbucket")}
                onUpdated={onUpdated}
              />
            </ProviderGroup>
          </>
        )}
      </QueryState>

      <SidePanel
        open={webhookHost !== null}
        onOpenChange={(open) => { if (!open) setWebhookHost(null); }}
        title={t("connections.webhookPanelTitle", { name: webhookHost ? HOST_NAME[webhookHost] : "" })}
        description={t("webhooks.subtitle")}
      >
        {webhookHost && <WebhookPanel key={webhookHost} provider={webhookHost} />}
      </SidePanel>
    </PageShell>
  );
}
