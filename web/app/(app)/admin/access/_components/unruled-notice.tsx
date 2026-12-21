"use client";

// Page-local: replaces the amber UnruledBanner with one info Callout that says what to do.

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { unruledApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";

/** Repositories nobody but the administrators can see: no rule and no team grant. */
export function useUnruled() {
  const token = useToken();
  return useQuery({
    queryKey: ["access", "unruled"],
    queryFn: () => unruledApi.list(token!),
    enabled: !!token,
    // Only workspace administrators are answered; a refusal is no notice.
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
