// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * The plain rules shared by the two Insights views (Reviews at /analytics,
 * Delivery at /productivity): which periods exist, which of them each view
 * can ask its API for, which views a person is offered, and the sentences a
 * chart carries for anyone who cannot read it. No React here, so vitest can
 * pin them.
 */

export type InsightsView = "reviews" | "delivery";

/** The one period control: every value either API accepts. */
export const INSIGHTS_PERIODS = [7, 15, 30, 90, 180] as const;
export type InsightsPeriod = (typeof INSIGHTS_PERIODS)[number];

/** What each API accepts today (`ALLOWED_WINDOWS` in src/ee/analytics). */
export const VIEW_PERIODS: Record<InsightsView, readonly InsightsPeriod[]> = {
  reviews: [7, 30, 90],
  delivery: [15, 30, 90, 180],
};

export const DEFAULT_PERIOD: InsightsPeriod = 30;

export const VIEW_HREF: Record<InsightsView, string> = {
  reviews: "/analytics",
  delivery: "/productivity",
};

/** A period from the URL: a whole number from the list, else null. */
export function parsePeriod(raw: string | null | undefined): InsightsPeriod | null {
  if (!raw || !/^\d+$/.test(raw)) return null;
  const n = Number(raw);
  return (INSIGHTS_PERIODS as readonly number[]).includes(n) ? (n as InsightsPeriod) : null;
}

export function periodSupported(view: InsightsView, period: number): boolean {
  return (VIEW_PERIODS[view] as readonly number[]).includes(period);
}

/** The period a view actually asks for: the URL's when the view's API takes
 *  it, else 30 days. The URL keeps what was chosen, so going back to a view
 *  that supports it restores it. */
export function resolvePeriod(raw: string | null | undefined, view: InsightsView): InsightsPeriod {
  const p = parsePeriod(raw);
  return p !== null && periodSupported(view, p) ? p : DEFAULT_PERIOD;
}

/** Where the other view lives, carrying the period when that view can show it. */
export function viewHref(view: InsightsView, period: number): string {
  const base = VIEW_HREF[view];
  return periodSupported(view, period) && period !== DEFAULT_PERIOD ? `${base}?days=${period}` : base;
}

/** The views to offer. The current one is always there; the other only when
 *  the person may open it and the licence has it. Nothing is offered while a
 *  role is still loading (`undefined`). */
export function availableViews(opts: {
  current: InsightsView;
  canReviews: boolean | undefined;
  canDelivery: boolean | undefined;
}): InsightsView[] {
  const out: InsightsView[] = [];
  if (opts.current === "reviews" || opts.canReviews === true) out.push("reviews");
  if (opts.current === "delivery" || opts.canDelivery === true) out.push("delivery");
  return out;
}

/** "Peak" of a numeric series, 0 for an empty or all-zero one. */
export function peakOf(values: readonly number[]): number {
  return values.reduce((m, v) => (v > m ? v : m), 0);
}

export function totalOf(values: readonly number[]): number {
  return values.reduce((a, v) => a + v, 0);
}

/** Does a per-day series hold anything at all? Decides whether a chart draws
 *  its marks or keeps an empty frame with a sentence. */
export function hasAny(values: readonly number[]): boolean {
  return values.some((v) => v > 0);
}

/** The index of the largest value (the first one on a tie), -1 when all zero. */
export function peakIndex(values: readonly number[]): number {
  let at = -1;
  let best = 0;
  values.forEach((v, i) => {
    if (v > best) {
      best = v;
      at = i;
    }
  });
  return at;
}

/** Does any row hold a number above zero under any of `keys`? A chart of
 *  counts per bucket with nothing but zeros is an empty chart. */
export function anyPositive(rows: ReadonlyArray<Record<string, unknown>>, keys: readonly string[]): boolean {
  return rows.some((r) => keys.some((k) => typeof r[k] === "number" && (r[k] as number) > 0));
}

/** Does any row hold a number (zero included) under any of `keys`? A rate
 *  of 0% is something; a missing one is not. */
export function anyNumber(rows: ReadonlyArray<Record<string, unknown>>, keys: readonly string[]): boolean {
  return rows.some((r) => keys.some((k) => typeof r[k] === "number"));
}

/** The line under the title. The Reviews one names the cost only for whoever
 *  is shown the cost tile: owners and admins (the API leaves `cost_usd` out
 *  for an editor). */
export function subtitleKey(view: InsightsView, seesCost: boolean): string {
  if (view === "delivery") return "analytics.insights.subtitleDelivery";
  return seesCost ? "analytics.insights.subtitleReviews" : "analytics.insights.subtitleReviewsNoCost";
}
