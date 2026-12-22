"use client";

/**
 * How to connect an MCP client by signing in through the browser, one short
 * section per client. Shared by Settings > Editor access (one editor at a
 * time, in the "Connect an editor" dialog) and the 1C check's connect dialog
 * (all of them); `url` is the address each of them already computes for its
 * own endpoint.
 */

import { ExternalLinkIcon } from "lucide-react";

import { buttonVariants } from "@/components/ui/button";
import { CodeBlock } from "@/components/ui/code-block";
import { claudeConnectorLink } from "@/lib/claude-connector";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export type McpEditor = "claude-code" | "plugin" | "claude-ai" | "other";

/** The editors in the order a person picks from, with the key of each one's title. */
export const MCP_EDITORS: readonly { id: McpEditor; titleKey: string }[] = [
  { id: "claude-code", titleKey: "oauth.apps.client.cc.title" },
  { id: "plugin", titleKey: "oauth.apps.client.plugin.title" },
  { id: "claude-ai", titleKey: "oauth.apps.client.ca.title" },
  { id: "other", titleKey: "oauth.apps.client.other.title" },
];

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-1.5">
      <h3 className="text-sm font-medium">{title}</h3>
      {children}
    </section>
  );
}

function Note({ children }: { children: React.ReactNode }) {
  return <p className="text-xs text-[var(--color-muted-foreground)]">{children}</p>;
}

/** The small print that is not about one editor: the token route, and what to do
 *  when the browser says the connection is not allowed. Shown under "Trouble
 *  connecting?" in the dialog and at the end of the full list. */
export function McpConnectNotes() {
  const t = useT();
  return (
    <>
      <Note>{t("oauth.apps.tokenFallback")}</Note>
      <Note>{t("oauth.apps.client.access")}</Note>
    </>
  );
}

export function McpConnectInstructions({
  url, editor, showAddress = true,
}: {
  url: string;
  /** Only this editor's section, without the notes. Omit for all of them. */
  editor?: McpEditor;
  /** `claude-ai` repeats the address in its own block; a dialog that shows the
   *  address once at the top turns that off. */
  showAddress?: boolean;
}) {
  const t = useT();
  const generic = JSON.stringify({ mcpServers: { celmis: { url } } }, null, 2);
  const personal = claudeConnectorLink(url);
  const organization = claudeConnectorLink(url, true);
  const show = (id: McpEditor) => !editor || editor === id;
  return (
    <div className="space-y-4" data-testid="mcp-connect-instructions">
      {show("claude-code") && (
        <Section title={t("oauth.apps.client.cc.title")}>
          <CodeBlock label={t("oauth.apps.client.cc.title")} code={`claude mcp add --transport http celmis ${url}`} />
          <Note>{t("oauth.apps.client.cc.then")}</Note>
          <Note>{t("oauth.apps.client.cc.scope")}</Note>
        </Section>
      )}
      {show("plugin") && (
        <Section title={t("oauth.apps.client.plugin.title")}>
          <Note>{t("oauth.apps.client.plugin.body")}</Note>
        </Section>
      )}
      {show("claude-ai") && (
        <Section title={t("oauth.apps.client.ca.title")}>
          {personal && (
            <div className="flex flex-wrap items-center gap-2">
              <a href={personal} target="_blank" rel="noopener noreferrer"
                 data-testid="add-to-claude"
                 className={cn(buttonVariants({ size: "sm" }))}>
                <ExternalLinkIcon aria-hidden />{t("oauth.apps.client.ca.button")}
              </a>
              {organization && (
                <a href={organization} target="_blank" rel="noopener noreferrer"
                   className={cn(buttonVariants({ size: "sm", variant: "outline" }))}>
                  {t("oauth.apps.client.ca.buttonOrg")}
                </a>
              )}
            </div>
          )}
          {personal && <Note>{t("oauth.apps.client.ca.buttonNote")}</Note>}
          {showAddress && <CodeBlock label={t("oauth.apps.client.ca.title")} code={url} />}
          <Note>{t("oauth.apps.client.ca.body")}</Note>
        </Section>
      )}
      {show("other") && (
        <Section title={t("oauth.apps.client.other.title")}>
          <Note>{t("oauth.apps.client.other.body")}</Note>
          <CodeBlock label={t("oauth.apps.client.other.title")} code={generic} />
          <Note>{t("oauth.apps.client.other.file")}</Note>
        </Section>
      )}
      {!editor && <McpConnectNotes />}
    </div>
  );
}
