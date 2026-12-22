"use client";
// Page-local until the shared DataTable (F2) lands; replace then.

/**
 * The runs as a table: pull request, state, verdict, findings, when, and a
 * row menu. Below 768px each run is a two-line row instead — the pull request
 * on the first, state, verdict and counts on the second.
 *
 * A row opens its run; the pull-request cell is the real link (so it can be
 * reached by keyboard and opened in a new tab) and the rest of the row
 * forwards a click to it.
 */

import Link from "next/link";
import { useRouter } from "next/navigation";

import type { ReviewRunOut } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { relativeTime } from "@/lib/review-stages";
import { cn } from "@/lib/utils";
import { RunStatePill } from "@/components/ui/run-state";
import { SeverityCounts, toRunStatus, type Severity } from "@/components/ui/status";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { RunMenu } from "./run-actions";
import {
  hiddenHint, hiddenTotal, hostUrl, prKey, runHref, runPr, runState, severityCounts,
  shortRef, verdictKey,
} from "./run-helpers";

export type PrInfo = { title: string; url: string | null };

function useRunView(run: ReviewRunOut, prs: Map<string, PrInfo>) {
  const { t, locale } = useI18n();
  const pr = runPr(run);
  const info = prs.get(prKey(pr.repo, pr.number)) ?? null;
  const ref = shortRef(pr, run.pr_ref || t("reviews.unknownRef"));
  const state = runState(run);
  const vk = verdictKey(run);
  const failed = (run.agents_failed ?? []);
  const unfinished = (state === "partial" || state === "failed") && failed.length > 0;
  return {
    t, pr, info, ref, state, unfinished, failed,
    title: info?.title ?? "",
    verdict: vk ? t(vk) : "—",
    when: relativeTime(run.started_at, locale),
    whenFull: formatDateTime(run.started_at, locale),
    host: hostUrl(pr, info),
  };
}

const LABEL_KEYS: Record<Severity, string> = {
  critical: "reviews.sev.critical", error: "reviews.sev.error",
  warning: "reviews.sev.warning", info: "reviews.sev.info",
};

function Findings({ run }: { run: ReviewRunOut }) {
  const { t } = useI18n();
  const labels = {
    critical: t(LABEL_KEYS.critical), error: t(LABEL_KEYS.error),
    warning: t(LABEL_KEYS.warning), info: t(LABEL_KEYS.info),
  };
  const counts = severityCounts(run);
  const any = Object.values(counts).some((n) => (n ?? 0) > 0);
  const hidden = hiddenTotal(run);
  const state = runState(run);
  const ran = state === "complete" || state === "partial";
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
      {any ? (
        <SeverityCounts counts={counts} labels={labels} />
      ) : (
        <span className="text-[var(--color-muted-foreground)]">
          {ran ? t("reviews.runs.noFindings") : "—"}
        </span>
      )}
      {/* What the run hid before posting. Next to the counts it posted,
          because "3 findings" and "3 findings, 7 hidden" are different
          reviews, and the tooltip says which rule hid what. */}
      {hidden > 0 && (
        <span
          className="cursor-help text-xs text-[var(--color-muted-foreground)] underline decoration-dotted"
          title={hiddenHint(run, t)}
        >
          {t("reviews.hiddenCount", { count: hidden })}
          <span className="sr-only">: {hiddenHint(run, t)}</span>
        </span>
      )}
      {(run.drift_hits ?? 0) > 0 && !any && (
        <span className="text-xs text-[var(--color-muted-foreground)]">
          {t("reviews.runs.driftHits", { count: run.drift_hits ?? 0 })}
        </span>
      )}
    </span>
  );
}

function PrCell({ run, prs }: { run: ReviewRunOut; prs: Map<string, PrInfo> }) {
  const v = useRunView(run, prs);
  return (
    <div className="min-w-0">
      <Link
        href={runHref(run.id)}
        onClick={(e) => e.stopPropagation()}
        title={run.pr_ref}
        className="block min-w-0 truncate rounded text-dense focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
      >
        <span className="font-mono font-medium text-[var(--color-foreground)]">{v.ref}</span>
        {v.title && <span className="ml-2 text-[var(--color-foreground)]">{v.title}</span>}
      </Link>
      {v.unfinished && (
        <div className="mt-0.5 text-xs text-[var(--color-warning)]">
          {v.t("reviews.runs.agentsUnfinished", { count: v.failed.length })}
        </div>
      )}
    </div>
  );
}

function StateCell({ run }: { run: ReviewRunOut }) {
  const { t } = useI18n();
  const failed = (run.agents_failed ?? []).join(", ");
  return (
    <RunStatePill
      state={toRunStatus(runState(run))}
      title={failed ? t("reviews.agentsFailed", { agents: failed }) : undefined}
    />
  );
}

export function RunTable({
  runs, isAdmin, prs,
}: {
  runs: ReviewRunOut[];
  isAdmin: boolean;
  prs: Map<string, PrInfo>;
}) {
  const { t } = useI18n();
  const router = useRouter();
  return (
    <>
      <div className="hidden overflow-hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] md:block">
        <Table>
          <THead>
            <TR>
              <TH className="w-full">{t("reviews.runs.colPr")}</TH>
              <TH className="whitespace-nowrap">{t("reviews.runs.colState")}</TH>
              <TH className="whitespace-nowrap">{t("reviews.runs.colVerdict")}</TH>
              <TH className="whitespace-nowrap">{t("reviews.runs.colFindings")}</TH>
              <TH className="whitespace-nowrap">{t("reviews.runs.colWhen")}</TH>
              <TH className="w-12"><span className="sr-only">{t("reviews.runs.colActions")}</span></TH>
            </TR>
          </THead>
          <TBody>
            {runs.map((run, i) => (
              <DesktopRow key={run.id || `${run.pr_ref}-${i}`} run={run} isAdmin={isAdmin} prs={prs}
                open={() => router.push(runHref(run.id))} />
            ))}
          </TBody>
        </Table>
      </div>
      <ul className="divide-y divide-[var(--color-border)] overflow-hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] md:hidden">
        {runs.map((run, i) => (
          <PhoneRow key={run.id || `${run.pr_ref}-${i}`} run={run} isAdmin={isAdmin} prs={prs}
            open={() => router.push(runHref(run.id))} />
        ))}
      </ul>
    </>
  );
}

function DesktopRow({
  run, isAdmin, prs, open,
}: { run: ReviewRunOut; isAdmin: boolean; prs: Map<string, PrInfo>; open: () => void }) {
  const v = useRunView(run, prs);
  return (
    <TR onClick={open} className="cursor-pointer">
      <TD className="max-w-0 py-2.5"><PrCell run={run} prs={prs} /></TD>
      <TD className="whitespace-nowrap py-2.5"><StateCell run={run} /></TD>
      <TD className={cn("whitespace-nowrap py-2.5", v.verdict === "—" && "text-[var(--color-muted-foreground)]")}>
        {v.verdict}
      </TD>
      <TD className="py-2.5"><Findings run={run} /></TD>
      <TD className="whitespace-nowrap py-2.5 text-[var(--color-muted-foreground)]" title={v.whenFull}>
        {v.when}
      </TD>
      <TD className="py-1.5">
        <RunMenu run={run} isAdmin={isAdmin} hostUrl={v.host}
          label={v.t("reviews.runs.rowActions", { ref: v.ref })} />
      </TD>
    </TR>
  );
}

function PhoneRow({
  run, isAdmin, prs, open,
}: { run: ReviewRunOut; isAdmin: boolean; prs: Map<string, PrInfo>; open: () => void }) {
  const v = useRunView(run, prs);
  return (
    <li onClick={open} className="flex cursor-pointer items-start gap-2 px-3 py-3">
      <div className="min-w-0 flex-1 space-y-1.5">
        <PrCell run={run} prs={prs} />
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs">
          <StateCell run={run} />
          <span className="text-[var(--color-muted-foreground)]">{v.verdict}</span>
          <Findings run={run} />
          <span className="text-[var(--color-muted-foreground)]" title={v.whenFull}>{v.when}</span>
        </div>
      </div>
      <RunMenu run={run} isAdmin={isAdmin} hostUrl={v.host}
        label={v.t("reviews.runs.rowActions", { ref: v.ref })} />
    </li>
  );
}
