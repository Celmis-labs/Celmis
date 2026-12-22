"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * What the two Insights views have in common: one header (title, the review
 * tab row, a link to Review settings), one switch between the views, and one
 * period control. Each view still lives at its own route (/analytics and
 * /productivity); the switch moves between them and carries the period.
 */

import * as React from "react";
import { useRouter } from "next/navigation";

import { PageHeader } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Label } from "@/components/ui/label";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import {
  INSIGHTS_PERIODS, periodSupported, viewHref, availableViews, subtitleKey, type InsightsView,
} from "@/ee/analytics/insights-logic";
import { useT } from "@/lib/i18n";
import { useCanViewAnalytics } from "@/lib/use-analytics-access";
import { useFeatureOff } from "@/lib/use-capabilities";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";

/** The header of both views. `status` is a StatusPill (a sync is running).
 *  `seesCost` says the page shows what reviews cost: the Reviews view passes
 *  whether its summary carries `cost_usd`, which the API leaves out for an
 *  editor. Taken from the summary rather than the role, the subtitle names
 *  the cost exactly when the cost tile is there, with no change of wording
 *  while the role is still loading. */
export function InsightsHeader({ view, status, seesCost = false }: {
  view: InsightsView;
  status?: React.ReactNode;
  seesCost?: boolean;
}) {
  const t = useT();
  return (
    <PageHeader
      variant="current"
      title={t("analytics.insights.title")}
      status={status}
      description={t(subtitleKey(view, seesCost))}
      tabs={<SectionTabs set="review" />}
      overflow={[{ key: "review-settings", label: t("nav2.reviewSettings"), href: "/review-settings" }]}
    />
  );
}

/** The row under the header: the view switch, the one period control, and
 *  whatever else narrows the view (filters), which the view passes in. */
export function InsightsToolbar({ view, days, onDays, children }: {
  view: InsightsView;
  days: number;
  onDays: (n: number) => void;
  children?: React.ReactNode;
}) {
  const t = useT();
  const router = useRouter();
  const reviewsOff = useFeatureOff("review_analytics");
  const deliveryOff = useFeatureOff("productivity");
  const canAnalytics = useCanViewAnalytics();
  const canManage = useCanManageWorkspace();
  const views = availableViews({
    current: view,
    canReviews: canAnalytics === true && !reviewsOff,
    canDelivery: canManage === true && !deliveryOff,
  });
  return (
    <div className="flex flex-wrap items-start gap-2">
      {views.length > 1 && (
        <SegmentedControl
          label={t("analytics.insights.view")}
          semantics="tabs"
          value={view}
          onValueChange={(v) => {
            if (v !== view) router.push(viewHref(v, days));
          }}
          segments={views.map((v) => ({
            value: v,
            label: t(v === "reviews" ? "analytics.insights.reviews" : "analytics.insights.delivery"),
          }))}
        />
      )}
      <PeriodSelect view={view} value={days} onChange={onDays} />
      {children && <div className="min-w-0 flex-1 basis-64">{children}</div>}
    </div>
  );
}

/** One control, one list: 7, 15, 30, 90 and 180 days. A value the current
 *  view's API cannot give is listed and struck through, with the view that
 *  can, instead of being left out without a word. */
function PeriodSelect({ view, value, onChange }: { view: InsightsView; value: number; onChange: (n: number) => void }) {
  const t = useT();
  const id = React.useId();
  return (
    <>
      <Label htmlFor={id} className="sr-only">{t("analytics.window")}</Label>
      <Select
        id={id}
        value={String(value)}
        onChange={(v) => onChange(Number(v))}
        className="w-auto min-w-[8.5rem]"
        placeholder={t("analytics.window")}
        options={INSIGHTS_PERIODS.map((d) => ({
          value: String(d),
          label: t("analytics.days", { n: d }),
          disabled: !periodSupported(view, d),
          hint: periodSupported(view, d)
            ? undefined
            : t(view === "reviews" ? "analytics.insights.onlyDelivery" : "analytics.insights.onlyReviews"),
        }))}
      />
    </>
  );
}
