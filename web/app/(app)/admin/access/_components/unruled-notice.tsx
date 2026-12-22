"use client";

// Page-local: replaces the amber UnruledBanner with one info Callout that says what to do.

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { unruledApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";

/**
 * Is GET /api/access/unruled asked? Only for an owner or admin of the workspace
 * (or a global admin): the API answers anybody else 403, and while the role is
 * still loading (`undefined`) nothing is asked either.
 */
export function asksForUnruled(token: string | null, canManage: boolean | undefined): boolean {
  return !!token && canManage === true;
}

/** Repositories nobody but the administrators can see: no rule and no team grant.
 *  Reads the role itself, so no caller can send it for a member or an editor. */
export function useUnruled() {
  const token = useToken();
  // A role still loading (undefined) counts as no.
  const canManage = useCanManageWorkspace() === true;
  return useQuery({
    queryKey: ["access", "unruled"],
    queryFn: () => unruledApi.list(token!),
    enabled: asksForUnruled(token, canManage),
    retry: false,
  });
}

/**
 * One notice, not amber: "3 repositories have no rule: administrators only."
 * On Code access its action is "Show" (the list then narrows to them); on the
 * Teams tab it is a link to Code access. Nothing is drawn for nobody to see.
 */
export function UnruledNotice({
  count, onShow, showing = false,
}: {
  count: number;
  /** Code access: narrow the list to these repositories. Omit for a link. */
  onShow?: () => void;
  showing?: boolean;
}) {
  const t = useT();
  if (count <= 0) return null;
  return (
    <Callout
      tone="info"
      variant="soft"
      action={onShow ? (
        <Button variant="ghost" size="sm" aria-pressed={showing} onClick={onShow}>
          {showing ? t("admin.unruled.showAll") : t("admin.unruled.show")}
        </Button>
      ) : (
        <Link href="/admin/access" className={buttonVariants({ variant: "ghost", size: "sm" })}>
          {t("admin.unruled.openAccess")}
        </Link>
      )}
    >
      {t("admin.unruled.notice", { count: String(count) })}
    </Callout>
  );
}
