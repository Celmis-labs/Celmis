"use client";

/**
 * /admin/mcp-tokens — the superadmin issues, lists and revokes editor tokens.
 *
 * A token is for ONE person and a named list of repositories (exact slugs
 * and/or globs). The list is kept on the server and looked up on every call,
 * so changing it or revoking the token applies at once and nothing is
 * reissued. The token itself is on screen once, in a dialog, and never again.
 *
 * A token can also carry SHARED repositories: ones another workspace has chosen to
 * share with the token's workspace (/admin/sharing on the owner's side). They are
 * ticked one by one, never matched by a pattern, and a star never reaches them.
 * Only the superadmin sees any of this — the receiving workspace's other
 * administrators do not, by design — and a share ticked here is read through the
 * owner's rules on every call, so ending the share on the owner's side ends the
 * reading here at once.
 *
 * Three tabs, one list each: the tokens (a row opens a panel with its
 * repositories), the repositories shared with a workspace, and the call log.
 * "Issue a token" is a dialog; the token it makes is shown once.
 */

import { Suspense, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSession } from "next-auth/react";
import { PlusIcon } from "lucide-react";

import { mcpTokensApi, type McpTokenIssued } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button } from "@/components/ui/button";
import { LockedState } from "@/components/ui/locked-state";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CallsTab } from "./_components/calls-tab";
import { IssueDialog } from "./_components/issue-dialog";
import { IssuedDialog } from "./_components/issued-dialog";
import { SharedTab } from "./_components/shared-tab";
import { TokensTab } from "./_components/tokens-tab";

export default function McpTokensPage() {
  const { t } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const { data: session } = useSession();
  const allowed = Boolean(session?.isSuperadmin);
  const [tab, setTab] = useState<"tokens" | "shared" | "calls">("tokens");
  const [issueOpen, setIssueOpen] = useState(false);
  const [issued, setIssued] = useState<McpTokenIssued | null>(null);
  // The days the person asked for: a token that ends sooner was cut short by a share.
  const [askedDays, setAskedDays] = useState(30);

  const list = useQuery({
    queryKey: ["mcp-tokens"],
    queryFn: () => mcpTokensApi.list(token!),
    enabled: !!token && allowed,
  });
  // While there is nothing to list, "Issue a token" is the empty state's button
  // and not also the header's.
  const firstUse = tab === "tokens" && list.isSuccess && (list.data ?? []).length === 0;

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={t("mcpTokens.pageTitle")}
        description={t("mcpTokens.shortDescription")}
        tabs={<SectionTabs set="admin" />}
        primary={session && !allowed || firstUse ? undefined : (
          <Button onClick={() => setIssueOpen(true)}>
            <PlusIcon aria-hidden /> {t("mcpTokens.issueTitle")}
          </Button>
        )}
      />
      {session && !allowed ? (
        <LockedState
          title={t("mcpTokens.pageTitle")}
          description={t("mcpTokens.lockedWhat")}
          role={t("admin.users.lockedRole")}
        />
      ) : (
        <Tabs value={tab} onValueChange={(v) => setTab(v as typeof tab)}>
          <TabsList>
            <TabsTrigger value="tokens">{t("mcpTokens.tabTokens")}</TabsTrigger>
            <TabsTrigger value="shared">{t("mcpTokens.shared.tab")}</TabsTrigger>
            <TabsTrigger value="calls">{t("mcpTokens.tabCalls")}</TabsTrigger>
          </TabsList>
          <TabsContent value="tokens">
            <Suspense fallback={null}>
              <TokensTab list={list} onIssue={() => setIssueOpen(true)} />
            </Suspense>
          </TabsContent>
          <TabsContent value="shared"><SharedTab /></TabsContent>
          <TabsContent value="calls"><CallsTab /></TabsContent>
        </Tabs>
      )}

      <IssueDialog
        open={issueOpen}
        onOpenChange={setIssueOpen}
        tokens={list.data ?? []}
        onIssued={(r, days) => {
          setIssueOpen(false);
          setIssued(r);
          setAskedDays(days);
          qc.invalidateQueries({ queryKey: ["mcp-tokens"] });
        }}
      />
      <IssuedDialog issued={issued} askedDays={askedDays} onClose={() => setIssued(null)} />
    </PageShell>
  );
}
