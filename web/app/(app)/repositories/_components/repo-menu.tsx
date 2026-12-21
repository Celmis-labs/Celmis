"use client";

import {
  CpuIcon, FileTextIcon, GitBranchIcon, GitPullRequestIcon, LockKeyholeIcon,
  MoreHorizontalIcon, RefreshCwIcon, Trash2Icon, UploadIcon, UsersIcon, WebhookIcon,
} from "lucide-react";

import { useT } from "@/lib/i18n";
import type { RepoOut } from "@/lib/api";
import { isUpload } from "./repo-model";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

export type RowAction =
  | "index" | "docs" | "branch" | "pulls" | "access" | "webhook" | "versions"
  | "ownership" | "check" | "remove" | "purge";

/**
 * The row menu: everything the old row spread over chips, buttons and three
 * unlabelled icons. Remove and Purge sit apart at the end and are left out for
 * people who may not change the workspace; each opens its own confirmation.
 * Index and Generate documentation say why they are unavailable instead of
 * disappearing.
 */
export function RepoMenu({
  repo, indexed, busy, canManage, isSuperadmin, onAction, tourDocs = false, triggerClassName,
}: {
  repo: RepoOut;
  indexed: boolean;
  busy: boolean;
  canManage: boolean | undefined;
  isSuperadmin: boolean;
  onAction: (a: RowAction) => void;
  /** Carries the `generate-vault` spotlight anchor the setup guide points at. */
  tourDocs?: boolean;
  triggerClassName?: string;
}) {
  const t = useT();
  const item = (
    a: RowAction, icon: React.ReactNode, label: string,
    opts: { disabled?: boolean; hint?: string; danger?: boolean } = {},
  ) => (
    <DropdownMenuItem
      key={a}
      disabled={opts.disabled}
      onSelect={() => onAction(a)}
      title={opts.hint}
      className={opts.danger ? "gap-2 text-[var(--color-destructive)] focus:text-[var(--color-destructive)]" : "gap-2"}
    >
      {icon}
      {label}
    </DropdownMenuItem>
  );
  const ic = "size-4 shrink-0";
  // An archive has no host to branch, review pull requests on, or hook into.
  const hosted = !isUpload(repo);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label={t("repositories.rowMenu", { name: repo.full_name })}
          data-tour={tourDocs ? "generate-vault" : undefined}
          className={triggerClassName}
        >
          <MoreHorizontalIcon aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="min-w-56">
        {item("index", <CpuIcon aria-hidden className={ic} />, t("repositories.menuIndexNow"), {
          disabled: busy, hint: t("repositories.indexNowTitle"),
        })}
        {item("docs", <FileTextIcon aria-hidden className={ic} />, t("repositories.menuGenerateDocs"), {
          disabled: !indexed,
          hint: indexed ? t("repositories.generateVaultTitle") : t("repositories.needsIndexFirst"),
        })}
        {/* An upload has no remote to compare with: nothing to check. */}
        {hosted && item("check", <RefreshCwIcon aria-hidden className={ic} />, t("repositories.menuCheck"), {
          disabled: !indexed, hint: t("freshness.checkNowTitle"),
        })}
        {hosted && item("branch", <GitBranchIcon aria-hidden className={ic} />, t("repositories.menuChangeBranch"), {
          hint: t("repositories.branchChangeTitle"),
        })}
        {hosted && item("pulls", <GitPullRequestIcon aria-hidden className={ic} />, t("repositories.menuPulls"))}
        {item("access", <LockKeyholeIcon aria-hidden className={ic} />, t("repositories.menuAccess"))}
        {hosted && item("webhook", <WebhookIcon aria-hidden className={ic} />, t("repositories.menuWebhook"))}
        {item("ownership", <UsersIcon aria-hidden className={ic} />, t("repositories.menuOwnership"), {
          disabled: !indexed,
          hint: indexed ? t("repositories.rebuildOwnershipTitle") : t("repositories.needsIndexFirst"),
        })}
        {!hosted && isSuperadmin
          && item("versions", <UploadIcon aria-hidden className={ic} />, t("repositories.menuVersions"))}
        {canManage !== false && (
          <>
            <DropdownMenuSeparator />
            {item("remove", <Trash2Icon aria-hidden className={ic} />, t("repositories.menuRemove"), { danger: true })}
            {item("purge", <Trash2Icon aria-hidden className={ic} />, t("repositories.purgeLabel"), { danger: true })}
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
