"use client";

/**
 * /productivity — the route. AGPL; the page itself is enterprise
 * (web/ee/analytics, LICENSE_EE) and so is the API behind it (src/ee), under
 * the same licence feature as /analytics.
 *
 * Which one is drawn follows /api/capabilities and its contract: only an
 * explicit `productivity: false` — the API did not mount
 * /api/analytics/productivity because no licence grants it — shows the
 * "Enterprise" note. No answer, an error, or a document without the key
 * renders the page, which then makes its own request and handles its own
 * refusal. While the document is still loading a skeleton holds the place.
 */

import { ProductivityView } from "@/ee/analytics/productivity-view";
import { PageShell } from "@/components/page-shell";
import { LockedState } from "@/components/ui/locked-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/lib/i18n";
import { InsightsHeader } from "@/ee/analytics/insights-frame";
import { featureOff, useCapabilities } from "@/lib/use-capabilities";

export default function ProductivityPage() {
  const t = useT();
  const caps = useCapabilities();

  if (caps.isPending) {
    return (
      <PageShell width="wide">
        <Skeleton className="h-24" />
      </PageShell>
    );
  }

  if (featureOff(caps.data, "productivity")) {
    return (
      <PageShell width="wide">
        <InsightsHeader view="delivery" />
        <LockedState
          variant="module"
          moduleName={t("analytics.insights.title")}
          description={t("analytics.insights.measuresDelivery")}
        />
      </PageShell>
    );
  }

  return <ProductivityView />;
}
