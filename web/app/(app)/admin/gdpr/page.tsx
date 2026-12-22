"use client";

/**
 * /admin/gdpr — data export + right-to-erasure (Stage 21 parity).
 *
 * Exposes GET /api/gdpr/export/{user_id} and DELETE /api/gdpr/user/{user_id}
 * which previously had no UI.
 *
 * Stays GLOBAL admin, and the refusal now says why. Both endpoints are keyed
 * on a USER, not on a workspace, and a user belongs to as many workspaces as
 * they please: the export walks their chats, runs, credentials and
 * memberships with no workspace filter, and the erasure deactivates the
 * account and revokes every token everywhere. "Export/erasure of a
 * workspace's own data" would be a fair rule for a workspace owner — but
 * that is not what these two do, and handing them over would let one
 * tenant's owner read and switch off a person another tenant depends on.
 * Reasoning in src/api/routers/gdpr.py.
 *
 * One person is picked, then two sections act on them: export (the page's
 * primary action) and erase (a secondary button; the danger button is only in
 * its confirmation, which asks for the person's address to be typed).
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSession } from "next-auth/react";
import { toast } from "sonner";
import { DownloadIcon, Trash2Icon } from "lucide-react";

import { gdprApi, usersApi } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { type PickerOption } from "@/lib/pickers";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Combobox } from "@/components/combobox";
import { Button } from "@/components/ui/button";
import { CodeBlock } from "@/components/ui/code-block";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { ErrorState } from "@/components/ui/error-state";
import { Field } from "@/components/ui/field";
import { FormSection, FormSections } from "@/components/ui/form-section";
import { LockedState } from "@/components/ui/locked-state";
import { formatWhen } from "../_instance/format";

type LastExport = { who: string; at: string; sections: number; json: string };

export default function GdprPage() {
  const { t, locale } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const { data: session } = useSession();
  const { confirm, dialog } = useConfirm();
  const [picked, setPicked] = useState<PickerOption | null>(null);
  const [last, setLast] = useState<LastExport | null>(null);
  const userId = picked?.value ?? "";
  const locked = !!session && !session.isAdmin;

  const users = useQuery({
    queryKey: ["users", "directory", "gdpr"],
    queryFn: () => usersApi.list(token!, true),
    // The directory is global-admin-only. Asking for it behind a card that
    // already says "global admin required" only buys a 403 in the console.
    enabled: !!token && Boolean(session?.isAdmin),
  });

  const doExport = useMutation({
    mutationFn: () => gdprApi.exportData(token!, userId),
    onSuccess: (data) => {
      const json = JSON.stringify(data, null, 2);
      setLast({
        who: picked?.label ?? userId,
        at: new Date().toISOString(),
        sections: Object.keys(data).length,
        json,
      });
      const blob = new Blob([json], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `gdpr-export-${userId}.json`;
      a.click();
      URL.revokeObjectURL(url);
      toast.success(t("admin.gdpr.exportSuccess"));
    },
    onError: (e) =>
      toast.error(t("admin.gdpr.error", { message: (e as Error).message })),
  });

  const doErase = useMutation({
    mutationFn: () => gdprApi.erase(token!, userId),
    onSuccess: () => {
      toast.success(t("admin.gdpr.eraseSuccess"));
      qc.invalidateQueries({ queryKey: ["users", "directory", "gdpr"] });
      setPicked(null);
      setLast(null);
    },
    onError: (e) =>
      toast.error(t("admin.gdpr.error", { message: (e as Error).message })),
  });

  const options = useMemo<PickerOption[]>(
    () => (users.data ?? []).map((u) => ({
      value: u.id,
      label: u.email,
      hint: [
        u.name,
        u.is_admin ? t("admin.gdpr.optionAdmin").trim() : "",
        !u.is_active ? t("admin.gdpr.optionInactive").replace(/^[\s·]+/, "") : "",
      ].filter(Boolean).join(" · "),
    })),
    [users.data, t],
  );

  const header = (
    <PageHeader
      variant="current"
      title={t("admin.gdpr.pageTitle")}
      description={t("admin.gdpr.shortDescription")}
      tabs={<SectionTabs set="admin" />}
    />
  );

  if (locked) {
    return (
      <PageShell width="wide">
        {header}
        <LockedState
          title={t("admin.gdpr.pageTitle")}
          description={<>{t("admin.gdpr.lockedWhat")} {t("admin.gdpr.adminRequiredWhy")}</>}
          role={t("ui.frame.locked.roleGlobalAdmin")}
        />
      </PageShell>
    );
  }

  const none = !userId;
  const reasonId = "gdpr-pick-first";

  return (
    <PageShell width="wide">
      {header}

      <FormSections>
        <FormSection title={t("admin.gdpr.userLabel")} help={t("admin.gdpr.selectUserDescription")}>
          {users.isError ? (
            <ErrorState error={users.error} onRetry={() => users.refetch()} retrying={users.isFetching} />
          ) : (
            <Field label={t("admin.gdpr.selectUserTitle")}>
              {(p) => (
                <Combobox
                  id={p.id}
                  options={options}
                  selected={picked}
                  onSelect={(o) => { setPicked(o); setLast(null); }}
                  loading={users.isLoading}
                  format={(o) => (o.hint ? `${o.hint} · ${o.label}` : o.label)}
                  placeholder={users.isLoading ? t("admin.gdpr.usersLoading") : t("admin.gdpr.searchPlaceholder")}
                  emptyText={t("admin.gdpr.noMatches")}
                  clearLabel={t("ui.data.search.clear")}
                />
              )}
            </Field>
          )}
        </FormSection>

        <FormSection title={t("admin.gdpr.exportTitle")} help={t("admin.gdpr.exportHelp")}>
          <div className="space-y-2">
            <Button
              onClick={() => doExport.mutate()}
              disabled={none || doExport.isPending}
              aria-describedby={none ? reasonId : undefined}
            >
              <DownloadIcon aria-hidden />
              {doExport.isPending ? "…" : t("admin.gdpr.exportButton")}
            </Button>
            {none && (
              <p id={reasonId} className="text-xs text-[var(--color-muted-foreground)]">
                {t("admin.gdpr.pickFirst")}
              </p>
            )}
          </div>
          {last && (
            <div className="space-y-2">
              <p className="text-sm text-[var(--color-muted-foreground)]">
                {t("admin.gdpr.lastExport", { when: formatWhen(last.at, locale), n: last.sections })}
                {" · "}
                <span className="font-mono text-xs">{last.who}</span>
              </p>
              <div className="max-h-96 overflow-auto rounded-lg">
                <CodeBlock code={last.json} label={t("admin.gdpr.lastExportTitle")} />
              </div>
            </div>
          )}
        </FormSection>

        <FormSection title={t("admin.gdpr.eraseTitle")} help={t("admin.gdpr.eraseHelp")}>
          <div className="space-y-2">
            <Button
              variant="outline"
              onClick={async () => {
                const ok = await confirm({
                  title: t("admin.gdpr.eraseConfirm"),
                  subject: picked?.label,
                  consequences: [
                    t("admin.gdpr.eraseEffectData"),
                    t("admin.gdpr.eraseEffectAccount"),
                    t("admin.gdpr.eraseEffectUndo"),
                  ],
                  typedConfirmation: picked?.label ?? "",
                  confirmLabel: t("admin.gdpr.eraseButton"),
                  danger: true,
                });
                if (ok) doErase.mutate();
              }}
              disabled={none || doErase.isPending}
              aria-describedby={none ? reasonId : undefined}
            >
              <Trash2Icon aria-hidden />
              {doErase.isPending ? "…" : `${t("admin.gdpr.eraseButton")}…`}
            </Button>
            {none && (
              <p className="text-xs text-[var(--color-muted-foreground)]">{t("admin.gdpr.pickFirst")}</p>
            )}
          </div>
        </FormSection>
      </FormSections>
      {dialog}
    </PageShell>
  );
}
