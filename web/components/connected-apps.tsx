"use client";

/**
 * Settings > Editor access: the editors and apps that signed in through the
 * browser, and the "Connect an editor" dialog that says how to add one.
 *
 * An MCP client given only the address signs in through the browser. Everyone
 * sees their own connections; an owner or admin of a workspace also sees the
 * ones made in it, and a platform admin sees all of them. The web app's own
 * browser sign-ins are not connections and are never listed (the server
 * leaves them out). Revoking takes effect at once and asks first.
 */

import { useState, useSyncExternalStore } from "react";
import { useMutation, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { PlugIcon } from "lucide-react";
import { toast } from "sonner";

import { formatAgo, formatDay } from "@/components/editor-access-logic";
import { McpConnectInstructions, McpConnectNotes, MCP_EDITORS, type McpEditor } from "@/components/mcp-connect-instructions";
import { Button } from "@/components/ui/button";
import { CodeBlock } from "@/components/ui/code-block";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DataTable, type DataTableColumn } from "@/components/ui/data-table";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { OptionCard, OptionCardGroup } from "@/components/ui/option-card";
import { Stepper, type StepItem } from "@/components/ui/stepper";
import { oauthConnectionsApi, publicMcpUrl, type OAuthConnection } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

const noopSubscribe = () => () => {};

/** The address is only known in the browser: a store that never changes gives
 *  the server and the first client render each their own snapshot, with no
 *  mismatch (reading `window` in render rebuilt the tree and lost the theme). */
export function useMcpAddress(): string {
  return useSyncExternalStore(noopSubscribe, () => publicMcpUrl("/mcp/"), () => "/mcp/");
}

export function useConnectedApps(): UseQueryResult<OAuthConnection[]> {
  const token = useToken();
  return useQuery({
    queryKey: ["oauth-connections"],
    queryFn: () => oauthConnectionsApi.list(token!),
    enabled: !!token,
  });
}

export function ConnectedApps({
  query, onConnect,
}: { query: UseQueryResult<OAuthConnection[]>; onConnect: () => void }) {
  const t = useT();
  const { locale } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();

  const revoke = useMutation({
    mutationFn: (id: string) => oauthConnectionsApi.revoke(token!, id),
    onSuccess: () => {
      toast.success(t("oauth.apps.revoked"));
      qc.invalidateQueries({ queryKey: ["oauth-connections"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const rows = query.data ?? [];

  const columns: DataTableColumn<OAuthConnection>[] = [
    {
      id: "app",
      header: t("mcp.editor.colApp"),
      priority: 1,
      cell: (c) => (
        <>
          <span className="font-medium">{c.client_name}</span>
          <span className="ml-2 text-xs font-normal text-[var(--color-muted-foreground)]">{c.redirect_host}</span>
        </>
      ),
    },
    {
      id: "lastUsed",
      header: t("mcp.editor.colLastUsed"),
      priority: 2,
      cell: (c) => (c.last_used_at ? formatAgo(c.last_used_at, locale) : t("mcp.editor.neverUsed")),
    },
    {
      id: "signedIn",
      header: t("mcp.editor.colSignedIn"),
      priority: 3,
      mono: true,
      cell: (c) => formatDay(c.created_at, locale),
    },
  ];

  const detail = (c: OAuthConnection) => {
    const line = [
      c.workspace_name ? t("oauth.apps.workspace", { name: c.workspace_name }) : null,
      c.person ? t("oauth.apps.by", { person: c.person }) : null,
    ].filter(Boolean).join(" · ");
    if (!line && c.scopes.length === 0) return null;
    return (
      <span className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-0.5">
        {line && <span>{line}</span>}
        {c.scopes.length > 0 && <span className="font-mono text-2xs">{c.scopes.join(" ")}</span>}
      </span>
    );
  };

  if (query.isError) {
    return <ErrorState error={query.error} onRetry={() => query.refetch()} retrying={query.isFetching} />;
  }

  const empty = (
    <EmptyState
      variant="first-use"
      icon={PlugIcon}
      title={t("mcp.editor.emptyTitle")}
      description={t("mcp.editor.emptyBody")}
      action={<Button onClick={onConnect}>{t("mcp.editor.connect")}</Button>}
    />
  );

  return (
    <div data-testid="connected-apps">
      <DataTable
        label={t("mcp.editor.connectedTitle")}
        columns={columns}
        rows={rows}
        rowId={(c) => c.id}
        rowLabel={(c) => c.client_name}
        rowDetail={detail}
        rowMenu={(c) => [
          {
            id: "revoke",
            label: t("oauth.apps.revoke"),
            destructive: true,
            disabled: revoke.isPending,
            onSelect: async () => {
              if (await confirm({
                title: t("mcp.editor.revokeAppTitle", { name: c.client_name }),
                description: t("mcp.editor.revokeAppBody"),
                confirmLabel: t("oauth.apps.revoke"),
                danger: true,
              })) revoke.mutate(c.id);
            },
          },
        ]}
        loading={query.isLoading}
        empty={empty}
      />
      {dialog}
    </div>
  );
}

/** Two steps: pick the editor, then the one command or address for it. The
 *  server address stands once at the top, in both. */
export function ConnectEditorDialog({
  open, onOpenChange,
}: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useT();
  const url = useMcpAddress();
  const [step, setStep] = useState<"pick" | "connect">("pick");
  const [editor, setEditor] = useState<McpEditor>("claude-code");

  // Start from the first step each time it is opened, however it was closed
  // (the footer buttons included): the dialog stays mounted.
  const change = (next: boolean) => {
    if (!next) setStep("pick");
    onOpenChange(next);
  };

  const steps: StepItem[] = [
    { id: "pick", title: t("mcp.editor.stepPick") },
    { id: "connect", title: t("mcp.editor.stepConnect") },
  ];

  return (
    <Dialog
      open={open}
      onOpenChange={change}
    >
      <DialogContent size="md" closeLabel={t("ui.forms.dialog.close")}>
        <DialogHeader>
          <DialogTitle>{t("mcp.editor.connect")}</DialogTitle>
          <DialogDescription>{t("oauth.apps.connectBody")}</DialogDescription>
        </DialogHeader>

        <CodeBlock label={t("mcp.editor.addressLabel")} code={url} />

        <Stepper steps={steps} current={step} orientation="horizontal" label={t("mcp.editor.connect")} />

        {step === "pick" ? (
          <OptionCardGroup label={t("mcp.editor.stepPick")}>
            {MCP_EDITORS.map((e) => (
              <OptionCard
                key={e.id}
                name="mcp-editor"
                value={e.id}
                checked={editor === e.id}
                onCheckedChange={() => setEditor(e.id)}
                title={t(e.titleKey)}
              />
            ))}
          </OptionCardGroup>
        ) : (
          <div className="space-y-4">
            <McpConnectInstructions url={url} editor={editor} showAddress={false} />
            <details className="rounded-lg border border-[var(--color-border)] px-3 py-2 text-sm">
              <summary className="cursor-pointer select-none font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]">
                {t("mcp.editor.trouble")}
              </summary>
              <div className="mt-2 space-y-2">
                <p className="text-xs text-[var(--color-muted-foreground)]">{t("mcp.troubleBody")}</p>
                <McpConnectNotes />
              </div>
            </details>
          </div>
        )}

        <DialogFooter>
          {step === "pick" ? (
            <>
              <Button variant="ghost" onClick={() => change(false)}>{t("common.cancel")}</Button>
              <Button onClick={() => setStep("connect")}>{t("mcp.editor.next")}</Button>
            </>
          ) : (
            <>
              <Button variant="ghost" onClick={() => setStep("pick")}>{t("ui.forms.dialog.back")}</Button>
              <Button onClick={() => change(false)}>{t("ui.forms.dialog.close")}</Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
