"use client";

/** Delivery: which repositories the delivery metrics read, how far the
 *  reading has got, and what counts as a deployment, a revert or a bot. The
 *  panel is the one the Insights › Delivery page used to hold, unchanged. */

import { useT } from "@/lib/i18n";
import { featureOff, useCapabilities } from "@/lib/use-capabilities";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { SyncPanel, useSyncOverview } from "@/ee/analytics/productivity-sync";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { SectionFrame } from "@/components/review-settings/field";

export function DeliverySection() {
  const t = useT();
  const caps = useCapabilities();
  // Owner or admin, as the API enforces: it names people and holds the sync settings.
  const allowed = useCanManageWorkspace();
  const off = featureOff(caps.data, "productivity");
  const sync = useSyncOverview(allowed === true && !off);

  let body: React.ReactNode;
  if (off) {
    body = (
      <EmptyState
        title={t("enterprise.productivity.title")}
        description={t("enterprise.productivity.desc")}
      />
    );
  } else if (allowed === undefined) {
    body = <Skeleton className="h-28 rounded-xl" />;
  } else if (allowed === false) {
    body = (
      <EmptyState
        title={t("productivity.forbiddenTitle")}
        description={t("productivity.forbiddenDesc")}
      />
    );
  } else if (sync.isError) {
    body = <ErrorState error={sync.error} onRetry={() => void sync.refetch()} retrying={sync.isFetching} />;
  } else {
    body = <SyncPanel sync={sync.data} />;
  }

  return (
    <SectionFrame
      id="delivery"
      title={t("reviewSettings.nav.name.delivery")}
      description={t("reviewSettings.delivery.desc")}
    >
      <div className="min-w-0 max-w-[45rem]">{body}</div>
    </SectionFrame>
  );
}
