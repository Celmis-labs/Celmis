"use client";

/**
 * /factory/runs/[runId] — one attempt at one stage: where it ran, what it
 * cost, and the evidence it left (design §7.2, §4.3). Evidence keeps checks
 * and the agent's own claims apart (see EvidenceList).
 */

import { use } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeftIcon, ExternalLinkIcon } from "lucide-react";

import { FactoryGate, LicenceBanner, NotFound } from "@/app/(app)/factory/_components/states";
import {
  EvidenceList, LocalModelNote, Row, RunPill, stageLabelKey,
} from "@/app/(app)/factory/_components/parts";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { SkeletonRows } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import { factoryApi, safeHref, usd, type FactoryStatusDoc } from "@/lib/factory";
import { formatDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

export default function FactoryRunPage({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = use(params);
  return <FactoryGate>{(status) => <RunView runId={runId} status={status} />}</FactoryGate>;
}

function RunView({ runId, status }: { runId: string; status: FactoryStatusDoc }) {
  const t = useT();
  const token = useToken();
  const run = useQuery({
    queryKey: ["factory-run", runId],
    queryFn: () => factoryApi.run(token!, runId),
    enabled: !!token,
  });
  const taskId = run.data?.task_id;
  const task = useQuery({
    queryKey: ["factory-task", taskId],
    queryFn: () => factoryApi.task(token!, taskId!),
    enabled: !!token && !!taskId,
  });

  const missing = run.isError && run.error instanceof ApiError && run.error.status === 404;
  const r = run.data;
  if (missing) {
    // The same page as a task that is not there.
    return <NotFound title={t("factory.run.missingTitle")} body={t("factory.run.missingBody")} />;
  }
  const title = r
    ? t("factory.run.title", { stage: t(stageLabelKey(r.stage)), attempt: r.attempt })
    : t(run.isError ? "factory.loadFailed" : "factory.loading");
  const pr = safeHref(r?.pr_url);

  return (
    <PageShell width="wide">
      <Link
        href={taskId ? `/factory/${taskId}` : "/factory"}
        className="inline-flex items-center gap-1 text-sm text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)]"
      >
        <ArrowLeftIcon aria-hidden className="size-4" />
        {task.data ? task.data.title : t("factory.back")}
      </Link>
      <PageHeader
        title={title}
        badge={r ? <RunPill run={r} /> : undefined}
        tabs={<SectionTabs set="agent" />}
      />
      <LicenceBanner status={status} />

      {run.isPending ? (
        <SkeletonRows rows={4} />
      ) : run.isError ? (
        <div className="space-y-3">
          <Callout tone="danger">{run.error.message || t("factory.loadFailed")}</Callout>
          <Button variant="outline" size="sm" onClick={() => run.refetch()}>
            {t("factory.retry")}
          </Button>
        </div>
      ) : (
        <>
          <LocalModelNote runs={[run.data]} />
          <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
            <Card>
              <CardHeader>
                <CardTitle>{t("factory.tab.evidence")}</CardTitle>
              </CardHeader>
              <CardContent>
                <EvidenceList evidence={run.data.evidence} />
              </CardContent>
            </Card>
            <aside aria-label={t("factory.run.details")}>
              <Card>
                <CardContent className="pt-5 text-sm sm:pt-6">
                  <dl className="space-y-3">
                    <Row label={t("factory.side.runner")}>
                      {t(`factory.placement.${run.data.placement === "server" ? "server" : "local"}`)}
                    </Row>
                    <Row label={t("factory.run.engine")}>{run.data.engine || "—"}</Row>
                    <Row label={t("factory.side.branch")}>
                      {run.data.branch ? (
                        <code className="break-all font-mono text-xs">{run.data.branch}</code>
                      ) : (
                        "—"
                      )}
                    </Row>
                    <Row label={t("factory.side.pr")}>
                      {pr ? (
                        <a
                          href={pr}
                          target="_blank"
                          rel="noreferrer noopener"
                          className="inline-flex items-center gap-1 underline underline-offset-2"
                        >
                          {t("factory.side.prOpen")}
                          <ExternalLinkIcon aria-hidden className="size-3" />
                        </a>
                      ) : (
                        "—"
                      )}
                    </Row>
                    <Row label={t("factory.side.budget")}>
                      {run.data.budget_usd > 0
                        ? t("factory.side.budgetOf", {
                            spent: usd(run.data.spent_usd),
                            limit: usd(run.data.budget_usd),
                          })
                        : t("factory.side.budgetNoLimit", { spent: usd(run.data.spent_usd) })}
                    </Row>
                    <Row label={t("factory.run.tokens")}>
                      {t("factory.run.tokensValue", {
                        input: run.data.tokens_in.toLocaleString(),
                        output: run.data.tokens_out.toLocaleString(),
                      })}
                    </Row>
                    <Row label={t("factory.run.started")}>{formatDateTime(run.data.started_at)}</Row>
                    <Row label={t("factory.run.finished")}>{formatDateTime(run.data.finished_at)}</Row>
                  </dl>
                  {run.data.status_reason && (
                    <p className="mt-3 border-t border-[var(--color-border)] pt-3 text-[var(--color-muted-foreground)]">
                      {run.data.status_reason}
                    </p>
                  )}
                </CardContent>
              </Card>
            </aside>
          </div>
        </>
      )}
    </PageShell>
  );
}
