"use client";

// Page-local: no shared component for this yet (the one-time display of a
// freshly issued editor token and the file that carries it).

import { type McpTokenIssued } from "@/lib/api";
import { dayOf, wasShortened } from "@/lib/sharing";
import { useI18n } from "@/lib/i18n";
import { Callout } from "@/components/ui/callout";
import { CodeBlock } from "@/components/ui/code-block";
import { FormDialog } from "@/components/ui/form-dialog";

export function IssuedDialog({
  issued, askedDays, onClose,
}: {
  issued: McpTokenIssued | null;
  askedDays: number;
  onClose: () => void;
}) {
  const { t } = useI18n();
  return (
    <FormDialog
      open={!!issued}
      onOpenChange={(open) => { if (!open) onClose(); }}
      size="md"
      title={t("mcpTokens.issuedTitle")}
      description={t("mcpTokens.issuedDescription")}
      submitLabel={t("mcpTokens.close")}
      onSubmit={onClose}
      oneTimeSecret
    >
      {issued && (
        <div className="space-y-3">
          {wasShortened(issued.expires_at, askedDays, (issued.shares ?? []).length > 0) && (
            <Callout variant="soft" tone="info">
              {t("mcpTokens.shared.shortened")}{" "}
              {t("mcpTokens.expires", { date: dayOf(issued.expires_at) })}
            </Callout>
          )}
          <CodeBlock code={issued.token} label={t("mcpTokens.copy")} shownOnce={t("mcpTokens.shownOnce")} />
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("mcpTokens.snippetHint")}</p>
          <CodeBlock
            code={JSON.stringify(issued.mcp_json ?? {}, null, 2)}
            label=".mcp.json"
          />
          <p className="text-xs">
            {t("mcpTokens.matchedHint", { count: String(issued.matched_repos.length) })}
          </p>
        </div>
      )}
    </FormDialog>
  );
}
