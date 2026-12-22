"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { ExternalLinkIcon, SparklesIcon } from "lucide-react";

import {
  branchesApi,
  openPullsApi,
  type OpenPull,
  type QueuedReview,
  type RepoOut,
  safeHttpUrl,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { relativeTime } from "@/lib/review-stages";
import { formatWhen } from "./repo-model";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Callout } from "@/components/ui/callout";
import { StatusPill, toRunStatus } from "@/components/ui/status";
import { BranchCombobox, toBranchResult } from "@/components/branch-combobox";
import { useConfirm } from "@/components/ui/confirm-dialog";

const PR_PAGE = 25;

/** The list of open PRs a person reviews by hand: every open PR of the
 *  repository whatever branch it targets, all provider pages, searchable,
 *  each with its last Celmis review. "Review" queues one; "Review all open
 *  PRs" queues every PR the filters show (at most `bulk_limit`), after a
 *  confirmation, through the same queue — so each run records its stages. */
export function PullList({ slug, repo }: { slug: string; repo: RepoOut }) {
  const token = useToken();
  const { t, locale } = useI18n();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const [branch, setBranch] = useState<string>("");
  const [sort, setSort] = useState<"newest" | "recently_updated" | "oldest">("newest");
  const [q, setQ] = useState("");
  const [targetedOnly, setTargetedOnly] = useState<"" | "true">("");
  const [offset, setOffset] = useState(0);

  const filters = {
    q: q.trim(), branch, sort, limit: PR_PAGE, offset, targeted_only: targetedOnly,
  };
  const prs = useQuery({
    queryKey: ["pulls", slug, filters],
    queryFn: () => openPullsApi.list(token!, slug, filters),
    enabled: !!token,
    placeholderData: keepPreviousData,
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["pulls", slug] });

  const answer = (r: QueuedReview) => {
    if (r.status === "duplicate") toast.info(t("repositories.reviewDuplicate"));
    else if (r.status === "failed") toast.error(r.reason || t("repositories.reviewFailed"));
    else toast.success(t("repositories.reviewQueued", { id: (r.run_id ?? "").slice(0, 8) }));
  };
  const trigger = useMutation({
    mutationFn: async (pr: OpenPull) => openPullsApi.review(token!, slug, pr.number),
    onSuccess: (r) => { answer(r); refresh(); },
    onError: (e: Error) => toast.error(e.message),
  });
  const bulk = useMutation({
    mutationFn: async () => openPullsApi.reviewAll(token!, slug, {
      q: q.trim(), branch: branch || null, confirm: true,
    }),
    onSuccess: (r) => {
      const left = r.skipped?.length ?? 0;
      toast.success(
        t("repositories.reviewAllQueued", { queued: r.queued, requested: r.requested })
        + (left ? ` ${t("repositories.reviewAllSkippedNote", { n: left })}` : ""),
      );
      refresh();
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const data = prs.data;
  const limit = data?.bulk_limit ?? 25;
  // "Review all" queues only PRs on a targeted base branch; the others would
  // be skipped by the orchestrator's gate, so they are not counted here.
  const reviewable = data?.targeted_total ?? 0;
  const patterns = (data?.effective_target_branches ?? []).join(", ");
  const tooMany = reviewable > limit;
  const onReviewAll = async () => {
    if (!data || reviewable === 0 || tooMany) return;
    const ok = await confirm({
      title: t("repositories.reviewAllTitle", { n: reviewable }),
      description: t("repositories.reviewAllDesc"),
      confirmLabel: t("repositories.reviewAllConfirm"),
    });
    if (ok) bulk.mutate();
  };
  const pick = <V,>(set: (v: V) => void) => (v: V) => { set(v); setOffset(0); };
  // The gate stays the authority; this only warns before a review that it
  // would skip is queued by hand.
  const onReview = async (pr: OpenPull) => {
    if (!pr.targeted) {
      const ok = await confirm({
        title: t("repositories.untargetedTitle"),
        description: t("repositories.untargetedDesc", {
          branch: pr.target_branch ?? "?", patterns,
        }),
        confirmLabel: t("repositories.untargetedConfirm"),
      });
      if (!ok) return;
    }
    trigger.mutate(pr);
  };

  return (
    <div>
      {dialog}
      <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)]/40 p-3">
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-baseline gap-x-2 text-sm font-semibold">
            {repo.provider === "gitlab" ? t("repositories.openMergeRequests") : t("repositories.openPullRequests")}
            {data && (
              <span className="text-xs font-normal tabular-nums text-[var(--color-muted-foreground)]">
                {t("repositories.prCount", { shown: data.total, total: data.open_total })}
              </span>
            )}
          </div>
          {/* Every row has its own Review, so the bulk action is the
              neutral solid one and no button on this list is filled teal:
              the list is a set of equal choices, not one obvious step. */}
          <Button
            size="sm"
            variant="secondary"
            disabled={!data || reviewable === 0 || tooMany || bulk.isPending}
            title={tooMany ? t("repositories.reviewAllTooMany", { n: reviewable, max: limit }) : undefined}
            onClick={onReviewAll}
          >
            <SparklesIcon />
            {t("repositories.reviewAll", { n: Math.min(reviewable, limit) })}
          </Button>
        </div>
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <Input
            aria-label={t("repositories.prSearch")}
            placeholder={t("repositories.prSearch")}
            value={q}
            onChange={(e) => pick(setQ)(e.target.value)}
            className="h-9 max-w-[18rem] text-sm sm:h-8 sm:text-xs"
          />
          <BranchCombobox
            value={branch}
            onChange={pick(setBranch)}
            search={(term) => branchesApi.forRepo(token!, slug, term).then(toBranchResult)}
            queryKey={["repo-branches", slug]}
            leadingOptions={[{ value: "", label: t("repositories.allTargetBranches") }]}
            disabled={!token}
            ariaLabel={t("repositories.sectionTargets")}
            className="h-9 max-w-[16rem] rounded-lg border-[var(--color-input)] bg-[var(--color-card)] px-2 text-sm sm:h-8 sm:text-xs"
          />
          {/* The trigger says only the value ("newest"); the group names it. */}
          <div role="group" aria-label={t("repositories.sortTitle")}>
          <Select
            value={sort}
            onChange={(v) => pick(setSort)(v as typeof sort)}
            options={[
              { value: "newest", label: t("repositories.sortNewest") },
              { value: "recently_updated", label: t("repositories.sortRecentlyUpdated") },
              { value: "oldest", label: t("repositories.sortOldest") },
            ]}
            className="h-9 px-2 text-sm sm:h-8 sm:text-xs"
          />
          </div>
          {patterns && (
            <div role="group" aria-label={t("repositories.prTargetFilter")}>
            <Select
              value={targetedOnly}
              onChange={(v) => pick(setTargetedOnly)(v as "" | "true")}
              options={[
                { value: "", label: t("repositories.targetFilterAll") },
                { value: "true", label: t("repositories.targetFilterTargeted") },
              ]}
              className="h-9 px-2 text-sm sm:h-8 sm:text-xs"
            />
            </div>
          )}
        </div>
        {tooMany && (
          <p className="mb-2 text-xs text-[var(--color-muted-foreground)]">
            {t("repositories.reviewAllTooMany", { n: reviewable, max: limit })}
          </p>
        )}
        {data?.truncated && (
          <p className="mb-2 text-xs text-[var(--color-warning)]">
            {t("repositories.prTruncated", { n: data.open_total })}
          </p>
        )}
        {prs.isLoading ? (
          <SkeletonRows rows={3} />
        ) : prs.error ? (
          <Callout tone="danger">{(prs.error as Error).message}</Callout>
        ) : (data?.items.length ?? 0) === 0 ? (
          <div className="rounded-md border border-dashed border-[var(--color-border-strong)] px-3 py-6 text-center text-sm text-[var(--color-muted-foreground)]">
            {t("repositories.noOpenPrs")}
          </div>
        ) : (
          <>
            <ul className="divide-y divide-[var(--color-border)] overflow-hidden rounded-md border border-[var(--color-border)] bg-[var(--color-card)]">
              {/* Row on desktop, stacked card on a phone — the title plus two
                  actions cannot share a 390px line without overflowing. */}
              {data!.items.map((pr) => (
                <li
                  key={`${pr.provider}-${pr.number}`}
                  className="flex flex-col gap-2 px-3 py-2.5 transition-colors hover:bg-[var(--color-accent)]/60 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="flex min-w-0 flex-col gap-0.5">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="shrink-0 font-mono text-xs text-[var(--color-muted-foreground)]">
                        #{pr.number}
                      </span>
                      <span className="truncate text-sm font-medium">{pr.title}</span>
                      {pr.draft && (
                        <Badge variant="outline">{t("repositories.draft")}</Badge>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-[var(--color-muted-foreground)]">
                      <span className="max-w-[22rem] truncate font-mono"
                        title={`${pr.target_branch ?? "?"} ← ${pr.source_branch ?? "?"}`}>
                        {pr.target_branch ?? "?"} ← {pr.source_branch ?? "?"}
                      </span>
                      {pr.author && <span>· {pr.author}</span>}
                      <span title={formatWhen(pr.updated_at, locale)}>
                        · {t("repositories.prUpdated", { time: relativeTime(pr.updated_at ?? pr.created_at, locale) })}
                      </span>
                      {!pr.targeted && (
                        <Badge variant="outline"
                          title={t("repositories.notTargetedHint", {
                            branch: pr.target_branch ?? "?", patterns,
                          })}>
                          {t("repositories.notTargeted")}
                        </Badge>
                      )}
                      {pr.last_review_status ? (
                        <StatusPill
                          status={toRunStatus(pr.last_review_status)}
                          title={pr.last_review_reason ?? undefined}
                          label={<>{t("repositories.lastReview")}: {t(`prs.review.${pr.last_review_status}`)}</>}
                        />
                      ) : (
                        <span className="text-[var(--color-subtle-foreground)]">· {t("repositories.notReviewed")}</span>
                      )}
                    </div>
                  </div>
                  <div className="flex items-center justify-end gap-2 sm:shrink-0">
                    <a
                      href={safeHttpUrl(pr.url)}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex min-h-9 items-center gap-0.5 text-xs text-[var(--color-muted-foreground)] hover:underline"
                    >
                      {t("repositories.viewLink")} <ExternalLinkIcon aria-hidden className="h-3 w-3" />
                      <span className="sr-only">#{pr.number}</span>
                    </a>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={trigger.isPending}
                      loading={trigger.isPending && trigger.variables?.number === pr.number}
                      onClick={() => onReview(pr)}
                    >
                      <SparklesIcon />
                      {t("repositories.reviewButton")}
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
            {data!.total > PR_PAGE && (
              <div className="mt-2 flex items-center justify-between text-xs tabular-nums text-[var(--color-muted-foreground)]">
                <span>
                  {t("issues.range", {
                    from: data!.offset + 1,
                    to: data!.offset + data!.items.length,
                    total: data!.total,
                  })}
                </span>
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" disabled={offset === 0}
                    onClick={() => setOffset(Math.max(0, offset - PR_PAGE))}>
                    {t("repositories.prev")}
                  </Button>
                  <Button size="sm" variant="outline"
                    disabled={data!.offset + data!.items.length >= data!.total}
                    onClick={() => setOffset(offset + PR_PAGE)}>
                    {t("repositories.next")}
                  </Button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
