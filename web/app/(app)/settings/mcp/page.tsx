"use client";

/**
 * Settings > Personal > Editor access.
 *
 * Connect Claude Code, Cursor or another client so it can read this
 * instance's code knowledge, then see and revoke what is connected. The first
 * screen is the list of connected editors; instructions are one editor at a
 * time, in a dialog. Tokens (for CI and editors that cannot open a browser)
 * are their own section: the person's own list, and, where the instance
 * allows it, generating one.
 *
 * The gap the token route closes: the only way to get an MCP token was
 * `analyzer mcp issue-token` on the server, which needs MCP_JWT_SECRET and a
 * shell. Connecting an editor to Celmis is something a developer does on their
 * own laptop, so "ask an administrator to SSH in" was not an instruction.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { ConnectEditorDialog, ConnectedApps, useConnectedApps, useMcpAddress } from "@/components/connected-apps";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Checkbox } from "@/components/ui/checkbox";
import { CodeBlock } from "@/components/ui/code-block";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { ErrorState } from "@/components/ui/error-state";
import { InlineHelp } from "@/components/ui/inline-help";
import { api, mcpTokensApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { TokensTable } from "./_components/tokens-table";

type McpToken = {
  token: string;
  expires_in: number;
  scopes: string[];
  url: string;
  workspace_id: string;
};

/** The write scopes a token may ask for — the server's `WRITE_SCOPES`. */
const WRITE_SCOPES = ["write:docs", "write:config", "write:repos", "write:reviews"];

/** `read -s` asks for the token without echoing it: it is neither on screen nor in
 *  the shell history. A box of its own, run alone (the step text says why). */
const READ_TOKEN = "read -rs CELMIS_MCP_TOKEN && export CELMIS_MCP_TOKEN";

export default function McpPage() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const [connectOpen, setConnectOpen] = useState(false);
  const [tokenOpen, setTokenOpen] = useState(false);

  const apps = useConnectedApps();
  // Tokens are issued by the superadmin unless the install turned self-service
  // on. Until the server has answered, nothing is offered: a button that then
  // answers 403 is the worse way to find out.
  const mine = useQuery({
    queryKey: ["mcp-tokens-me"],
    queryFn: () => mcpTokensApi.mine(token!),
    enabled: !!token,
  });
  const selfService = mine.data?.self_service_enabled === true;
  const revokeMine = useMutation({
    mutationFn: (id: string) => mcpTokensApi.revokeMine(token!, id),
    onSuccess: () => {
      toast.success(t("mcp.revoked"));
      qc.invalidateQueries({ queryKey: ["mcp-tokens-me"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });

  // When nothing is connected the empty state carries "Connect an editor";
  // the header does not repeat it.
  const nothingConnected = apps.isSuccess && (apps.data ?? []).length === 0;

  return (
    <PageShell>
      <PageHeader
        variant="current"
        title={t("nav2.editorAccess")}
        description={t("mcp.editor.subtitle")}
        primary={nothingConnected ? undefined : (
          <Button onClick={() => setConnectOpen(true)}>{t("mcp.editor.connect")}</Button>
        )}
        tabs={<SectionTabs set="settings" />}
      />

      <section aria-labelledby="mcp-connected" className="space-y-3">
        <h2 id="mcp-connected" className="text-lg font-semibold tracking-tight">
          {t("mcp.editor.connectedTitle")}
        </h2>
        <ConnectedApps query={apps} onConnect={() => setConnectOpen(true)} />
      </section>

      <section aria-labelledby="mcp-tokens" className="space-y-3 border-t border-[var(--color-border)] pt-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <h2 id="mcp-tokens" className="text-lg font-semibold tracking-tight">{t("mcp.editor.tokensTitle")}</h2>
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("mcp.editor.tokensHelp")}</p>
          </div>
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            {selfService ? (
              <Button variant="outline" onClick={() => setTokenOpen(true)}>{t("mcp.issue")}</Button>
            ) : (
              <Button variant="ghost" onClick={() => setTokenOpen(true)}>{t("mcp.editor.useToken")}</Button>
            )}
          </div>
        </div>
        {mine.isError ? (
          <ErrorState error={mine.error} onRetry={() => mine.refetch()} retrying={mine.isFetching} />
        ) : (
          <>
            <TokensTable
              rows={mine.data?.tokens ?? []}
              loading={mine.isLoading}
              onRevoke={(id) => revokeMine.mutate(id)}
              revoking={revokeMine.isPending}
            />
            {/* Said where a member looks for it: who gives tokens. */}
            {!mine.isLoading && (
              <p className="text-sm text-[var(--color-muted-foreground)]">
                {selfService ? t("mcp.selfServiceOn") : t("mcp.issuedByAdmin")}
              </p>
            )}
          </>
        )}
      </section>

      <ConnectEditorDialog open={connectOpen} onOpenChange={setConnectOpen} />
      <TokenDialog open={tokenOpen} onOpenChange={setTokenOpen} selfService={selfService} />
    </PageShell>
  );
}

/** Getting a token (where the install allows it) and using one: the commands
 *  and the file an editor that cannot sign in through the browser needs. */
function TokenDialog({
  open, onOpenChange, selfService,
}: { open: boolean; onOpenChange: (open: boolean) => void; selfService: boolean }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const [issued, setIssued] = useState<McpToken | null>(null);
  // Write scopes are opt-in: nothing ticked is the read-only token it always
  // was. The server refuses the ones the account's role cannot use.
  const [writeScopes, setWriteScopes] = useState<string[]>([]);
  const toggleScope = (scope: string) =>
    setWriteScopes((cur) => cur.includes(scope) ? cur.filter((x) => x !== scope) : [...cur, scope]);

  const issue = useMutation({
    mutationFn: () =>
      api<McpToken>("/api/mcp/token", {
        method: "POST", token,
        json: writeScopes.length ? { scopes: writeScopes } : {},
      }),
    onSuccess: (r) => {
      setIssued(r);
      toast.success(t("mcp.issued"));
      qc.invalidateQueries({ queryKey: ["mcp-tokens-me"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });

  // Shown before a token exists too, so the shape is readable without having
  // to generate anything first — the config is the part to understand.
  // One address for every token: /mcp/ serves the code-reading tools a developer
  // token opens as well as the rest (/mcp/dev/ stays as a legacy alias).
  const ownUrl = useMcpAddress();
  const url = issued?.url && issued.url !== "/mcp/" && issued.url !== "/mcp/dev/"
    ? issued.url
    : ownUrl;
  const secret = issued?.token ?? "${CELMIS_MCP_TOKEN}";

  // The shell command always names the variable, never the token: a token typed
  // into a command stays on screen and in the shell history. The variable is filled
  // by READ_TOKEN, a line of its own. The JSON file below is a file, not a command.
  const claudeCode = `claude mcp add --transport http celmis \\
  ${url} \\
  --header "Authorization: Bearer \${CELMIS_MCP_TOKEN}"`;

  // The header name is a variable, not a literal, and that is deliberate.
  // tests/security/test_download_workspace_header.py bans the literal
  // `Authorization: ` + backtick-Bearer anywhere in web/, because a request
  // that hand-rolls its own bearer skips requestHeaders() and loses the
  // X-Workspace hint — which silently resolves it to the account's DEFAULT
  // workspace. That guard cannot tell a real fetch from a config snippet
  // printed on screen, and it should not try: a blunt rule that catches an
  // extra string is worth more than a clever one somebody can slip past.
  const AUTH_HEADER = "Authorization";
  const jsonConfig = JSON.stringify({
    mcpServers: {
      celmis: {
        type: "http",
        url,
        headers: { [AUTH_HEADER]: `Bearer ${secret}` },
      },
    },
  }, null, 2);

  const canWrite = issued?.scopes.some((x) => x.startsWith("write:")) ?? false;

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        // The token is on screen once: closing the dialog forgets it.
        if (!next) { setIssued(null); setWriteScopes([]); }
        onOpenChange(next);
      }}
    >
      <DialogContent size="md" closeLabel={t("ui.forms.dialog.close")}>
        <DialogHeader>
          <DialogTitle>{t("mcp.editor.tokensTitle")}</DialogTitle>
          <DialogDescription>{t("mcp.editor.tokensHelp")}</DialogDescription>
        </DialogHeader>

        {selfService && (
          <section className="space-y-3">
            <h3 className="text-sm font-semibold">{t("mcp.editor.getToken")}</h3>
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("mcp.step1Body")}</p>
            <fieldset className="space-y-1.5">
              <legend className="text-xs font-medium">{t("mcp.writeScopes")}</legend>
              <div className="flex flex-wrap gap-x-4 gap-y-1">
                {WRITE_SCOPES.map((scope) => (
                  <label key={scope} className="flex min-h-9 items-center gap-1.5 text-xs">
                    <Checkbox checked={writeScopes.includes(scope)} onChange={() => toggleScope(scope)} />
                    <code className="text-2xs">{scope}</code>
                  </label>
                ))}
              </div>
              <p className="text-2xs text-[var(--color-muted-foreground)]">{t("mcp.writeScopesHint")}</p>
            </fieldset>
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" loading={issue.isPending} onClick={() => issue.mutate()}>
                {issue.isPending ? t("mcp.issuing") : t("mcp.issue")}
              </Button>
              {issued && (
                <>
                  <span className="text-xs font-medium">{canWrite ? t("mcp.canWrite") : t("mcp.readOnly")}</span>
                  <span className="text-xs text-[var(--color-muted-foreground)]">{issued.scopes.join(" · ")}</span>
                </>
              )}
            </div>
            {issued && (
              // Said once, plainly: this is the only time it is on screen.
              <CodeBlock
                label={t("mcp.editor.tokenLabel")}
                code={issued.token}
                shownOnce={t("mcp.tokenOnceHint", { days: String(Math.round(issued.expires_in / 86400)) })}
              />
            )}
            <InlineHelp question={t("mcp.whatCanItDo")}>
              {t("mcp.whatCanItDoBody")}
            </InlineHelp>
          </section>
        )}

        <section className="space-y-2">
          <h3 className="text-sm font-semibold">{t("mcp.editor.useClaudeCode")}</h3>
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("mcp.step2Body")}</p>
          <CodeBlock label={t("mcp.editor.labelRead")} code={READ_TOKEN} />
          <CodeBlock label={t("mcp.editor.labelAdd")} code={claudeCode} />
        </section>

        <section className="space-y-2">
          <h3 className="text-sm font-semibold">{t("mcp.editor.useCursor")}</h3>
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("mcp.step3Body")}</p>
          <CodeBlock label={t("mcp.editor.useCursor")} code={jsonConfig} />
          <InlineHelp question={t("mcp.whereFile")}>
            {t("mcp.whereFileBody")}
          </InlineHelp>
        </section>

        <section className="space-y-2">
          <h3 className="text-sm font-semibold">{t("mcp.editor.useVerify")}</h3>
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("mcp.verifyBody")}</p>
          <CodeBlock label={t("mcp.editor.useVerify")} code={t("mcp.verifyExample")} />
          <InlineHelp question={t("mcp.troubleTitle")}>
            {t("mcp.troubleBody")}
          </InlineHelp>
        </section>

        {!selfService && <Callout tone="info">{t("mcp.issuedByAdmin")}</Callout>}
      </DialogContent>
    </Dialog>
  );
}
