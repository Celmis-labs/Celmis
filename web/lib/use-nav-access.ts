"use client";

/**
 * What the new navigation needs to know about the signed-in person, read from
 * the hooks the classic tab row and sidebar already use: the session's two
 * global flags, the role in the active workspace, and /api/capabilities.
 *
 * `undefined` while a role loads counts as no, as it does in SectionTabs: an
 * entry that appears late is better than one that appears and is taken away.
 * A feature hides its entries only on an explicit `false` from the server.
 */

import { useMemo } from "react";
import { useSession } from "next-auth/react";

import { useFactoryStatus } from "@/lib/factory";
import { DESTINATIONS, type NavAccess } from "@/lib/navigation";
import { useCanEditPrompts, useCanViewAnalytics } from "@/lib/use-analytics-access";
import { featureOff, useCapabilities, useFeatureOff } from "@/lib/use-capabilities";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";

/** Is there a tab only holders of the grant may see? Until one is added
 *  (through `factoryTab`), nobody needs the answer and nothing is asked. */
const GRANT_TABS = DESTINATIONS.some((destination) => destination.tabs.some((tab) => tab.factoryOnly));

/** Does the signed-in person hold a Software Factory grant in the active
 *  workspace? The status document says so (`has_access`, the fetch the
 *  factory pages share under FACTORY_STATUS_KEY). It is asked only when a
 *  grant-only tab exists, the caller draws the new navigation (`needed`) and
 *  the server reports the factory available, so a server without it (the
 *  switch off, an older API) gets no request. Anything short of an explicit
 *  true is no, and every `factoryOnly` tab stays hidden. */
export function useFactoryAccess(needed = true): boolean {
  const available = useCapabilities().data?.features?.software_factory?.available === true;
  const ask = GRANT_TABS && needed && available;
  const has = useFactoryStatus({ enabled: ask }).data?.has_access === true;
  return ask && has;
}

export function useNavAccess(): NavAccess {
  const { data: session } = useSession();
  const isAdmin = Boolean(session?.isAdmin);
  const isSuperadmin = Boolean(session?.isSuperadmin);
  const analyticsOff = useFeatureOff("review_analytics");
  const canViewAnalytics = useCanViewAnalytics() === true && !analyticsOff;
  const canEdit = useCanEditPrompts() === true;
  const canManageWorkspace = useCanManageWorkspace() === true;
  const capabilities = useCapabilities().data;
  const hasFactoryAccess = useFactoryAccess();
  return useMemo(
    () => ({
      isAdmin,
      isSuperadmin,
      canViewAnalytics,
      canEdit,
      canManageWorkspace,
      hasFactoryAccess,
      featureOff: (feature: string) => featureOff(capabilities, feature),
    }),
    [isAdmin, isSuperadmin, canViewAnalytics, canEdit, canManageWorkspace, hasFactoryAccess, capabilities],
  );
}
