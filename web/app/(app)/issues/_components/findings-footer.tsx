// Page-local: no shared component for this yet.
"use client";

import { useQuery } from "@tanstack/react-query";

import { issuesApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { ratePercent } from "./issues-logic";

export const SUMMARY_DAYS = 30;

/** One line under the table: the implementation rate of merged pull requests,
 *  what is still open on the backlog and what the resolver closed by itself.
 *  A rate with nothing decided yet is a dash with the reason as its tooltip. */
export function FindingsFooter({ repo }: { repo: string }) {
  const t = useT();
  const token = useToken();
  const summary = useQuery({
    queryKey: ["issues-summary", repo, SUMMARY_DAYS],
    queryFn: () => issuesApi.summary(token!, { repo: repo || undefined, days: SUMMARY_DAYS }),
    enabled: !!token,
  });
  const s = summary.data;
  const rate = ratePercent(s?.implementation_rate);
  const pending = !s;
  return (
    <dl
      aria-label={t("issues.findings.footerLabel")}
      className="m-0 flex flex-wrap gap-x-8 gap-y-1 border-t border-[var(--color-border)] pt-3 text-sm text-[var(--color-muted-foreground)]"
    >
      <div className="flex items-baseline gap-1.5" title={t("issues.findings.rateHint", { days: SUMMARY_DAYS })}>
        <dt>{t("issues.findings.footerRate", { days: SUMMARY_DAYS })}</dt>
        <dd className="m-0 font-medium tabular-nums text-[var(--color-foreground)]">
          {pending ? "—" : rate ?? (
            <span title={t("issues.findings.rateNone")}>—<span className="sr-only"> {t("issues.findings.rateNone")}</span></span>
          )}
        </dd>
      </div>
      <div className="flex items-baseline gap-1.5">
        <dt>{t("issues.summary.backlog")}</dt>
        <dd className="m-0 font-medium tabular-nums text-[var(--color-foreground)]">{s?.backlog_open ?? "—"}</dd>
      </div>
      <div className="flex items-baseline gap-1.5" title={t("issues.summary.autoHint", { days: SUMMARY_DAYS })}>
        <dt>{t("issues.summary.auto")}</dt>
        <dd className="m-0 font-medium tabular-nums text-[var(--color-foreground)]">{s?.auto_resolved ?? "—"}</dd>
      </div>
    </dl>
  );
}
