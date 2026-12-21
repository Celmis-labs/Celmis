"use client";

import { useSession } from "next-auth/react";

import { Callout } from "@/components/ui/callout";
import { LockedState } from "@/components/ui/locked-state";
import { useT } from "@/lib/i18n";

/**
 * Client-side gate for global-admin-only pages.
 *
 * Shows a warning Callout instead of the page content when the signed-in
 * user is not a global admin. While the session is still loading the
 * children render as usual — the API enforces the real authorization, this
 * gate only replaces confusing 403 noise with an explanation.
 *
 * `look="locked"` draws the explanation as `LockedState` (what the page is,
 * which role opens it, a way back) instead of the amber Callout. Off by
 * default: each page switches to it together with its new header, which it
 * keeps rendering above the gate.
 */
export function AdminGate({
  children,
  look = "callout",
  title,
  description,
}: {
  children: React.ReactNode;
  look?: "callout" | "locked";
  /** `look="locked"`: what the page is, e.g. "Server logs". */
  title?: string;
  /** `look="locked"`: what the page does, one sentence. */
  description?: React.ReactNode;
}) {
  const { data: session } = useSession();
  const t = useT();

  if (session && !session.isAdmin) {
    if (look === "locked") {
      return (
        <LockedState
          title={title}
          description={description}
          role={t("ui.frame.locked.roleGlobalAdmin")}
        />
      );
    }
    return (
      <div className="mx-auto w-full max-w-4xl p-8">
        <Callout tone="warning">{t("common.adminOnly")}</Callout>
      </div>
    );
  }
  return <>{children}</>;
}
