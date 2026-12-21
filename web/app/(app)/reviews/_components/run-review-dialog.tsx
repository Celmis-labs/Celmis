"use client";

/**
 * "Run review": pick a repository and one of its open pull requests (or paste
 * a link), say whether the review posts its comments, queue it. The form is
 * the one the page always had; it lives in a dialog now, so firing a review
 * is one action on the list and not a card beside it.
 */

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ExternalLinkIcon, GitPullRequestIcon, SparklesIcon } from "lucide-react";

import {
  api, openPullsApi, safeHttpUrl, type OpenPull, type RepoOut, type ReviewRunOut,
} from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { PrCombobox } from "@/components/pr-combobox";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { looksLikePrRef, prRefOf, restoreFocus } from "./run-helpers";

export function RunReviewDialog({
  open, onOpenChange, returnFocusTo,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  /** The element that opened it; focus goes back there on close. */
  returnFocusTo?: HTMLElement | null;
}) {
  const t = useT();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl" onCloseAutoFocus={restoreFocus(returnFocusTo)}>
        <DialogHeader>
          <DialogTitle>{t("reviews.triggerTitle")}</DialogTitle>
          <DialogDescription>{t("reviews.mtDescription")}</DialogDescription>
        </DialogHeader>
        <RunReviewForm onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function RunReviewForm({ onDone }: { onDone: () => void }) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const [post, setPost] = useState(true);
  // Two ways in: pick an open PR (default) or paste a ref/URL by hand for
  // repos that aren't registered here.
  const [manual, setManual] = useState(false);
  const [slug, setSlug] = useState("");
  const [prRef, setPrRef] = useState("");
  const [manualRef, setManualRef] = useState("");
  const [refError, setRefError] = useState(false);

  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  // One repo → nothing to choose, so pre-select it without an effect.
  const repoList = repos.data ?? [];
  const effSlug = slug || (repoList.length === 1 ? repoList[0].slug : "");
  // Every open PR, any target branch (the server walks every provider page);
  // the first 200 newest are offered here, the Repositories page pages them.
  const prs = useQuery({
    queryKey: ["pulls", effSlug, { sort: "newest", limit: 200 }],
    queryFn: () => openPullsApi.list(token!, effSlug, { sort: "newest", limit: 200 }),
    enabled: !!token && !!effSlug && !manual,
  });
  // The picker filters what it has. When the repo has more open PRs than the
  // 200 loaded, a typed term is also sent to the server (same `q` the
  // Repositories page uses) so older PRs can still be found.
  const [prTerm, setPrTerm] = useState("");
  const [pickedPr, setPickedPr] = useState<OpenPull | null>(null);
  const loaded = prs.data?.items ?? [];
  const hasMore = (prs.data?.open_total ?? 0) > loaded.length;
  const prSearch = useQuery({
    queryKey: ["pulls", effSlug, { sort: "newest", limit: 200, q: prTerm }],
    queryFn: () => openPullsApi.list(token!, effSlug, { sort: "newest", limit: 200, q: prTerm }),
    enabled: !!token && !!effSlug && !manual && hasMore && prTerm !== "",
    placeholderData: (prev) => prev,
  });
  const prItems = hasMore && prTerm !== "" && prSearch.data ? prSearch.data.items : loaded;
  const selectedPr = prItems.find((p) => prRefOf(p) === prRef)
    ?? (pickedPr && prRefOf(pickedPr) === prRef ? pickedPr : undefined);
  const ref = manual ? manualRef.trim() : prRef;

  const trigger = useMutation({
    mutationFn: async (form: { pr_ref: string; post_comments: boolean }) =>
      api<ReviewRunOut>("/api/reviews/trigger", { method: "POST", token, json: form }),
    onSuccess: (res) => {
      toast.success(t("reviews.reviewQueued", { id: res.id.slice(0, 8) }));
      qc.invalidateQueries({ queryKey: ["history"] });
      onDone();
    },
    onError: (e: Error) => toast.error(e.message),
  });

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (!ref) return;
        if (manual && !looksLikePrRef(ref)) { setRefError(true); return; }
        trigger.mutate({ pr_ref: ref, post_comments: post });
      }}
    >
      {manual ? (
        <div>
          <Label htmlFor="pr-ref">{t("reviews.prRefLabel")}</Label>
          <Input
            id="pr-ref"
            name="pr_ref"
            value={manualRef}
            onChange={(e) => { setManualRef(e.target.value); setRefError(false); }}
            aria-invalid={refError || undefined}
            aria-describedby={refError ? "pr-ref-error" : undefined}
            placeholder="github:owner/repo#42  ·  https://gitlab.com/.../!17"
          />
          <p className="mt-1 text-xs text-[var(--color-muted-foreground)]">
            {t("reviews.prRefHint")} <code className="font-mono">provider:owner/repo#NUM</code>.
          </p>
          {refError && (
            <p id="pr-ref-error" role="alert" className="mt-1 text-xs text-[var(--color-destructive)]">
              {t("reviews.run.prRefInvalid")}
            </p>
          )}
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          <div>
            <Label htmlFor="run-repo">{t("reviews.repoLabel")}</Label>
            <Select
              id="run-repo"
              className="w-full"
              value={effSlug}
              onChange={(v) => { setSlug(v); setPrRef(""); setPickedPr(null); setPrTerm(""); }}
              placeholder={t("common.select")}
              disabled={repoList.length === 0}
              options={repoList.map((r) => ({ value: r.slug, label: r.full_name }))}
            />
          </div>
          {repos.isLoading ? (
            <Skeleton className="h-9 w-full" />
          ) : repoList.length === 0 ? (
            <EmptyState
              icon={GitPullRequestIcon}
              title={t("reviews.mtNoRepos")}
              description={t("reviews.mtNoReposHint")}
              className="py-6"
              action={(
                <Link href="/repositories" className={buttonVariants({ variant: "outline", size: "sm" })}>
                  {t("reviews.runs.addRepo")}
                </Link>
              )}
            />
          ) : !effSlug ? (
            <EmptyState
              icon={GitPullRequestIcon}
              title={t("reviews.mtPickRepo")}
              description={t("reviews.mtPickRepoHint")}
              className="py-6"
            />
          ) : prs.isLoading ? (
            <Skeleton className="h-9 w-full" />
          ) : prs.error ? (
            <Callout tone="danger">
              {t("reviews.mtPrsFailed", { message: (prs.error as Error).message })}
            </Callout>
          ) : loaded.length === 0 ? (
            <EmptyState
              icon={GitPullRequestIcon}
              title={t("reviews.mtNoPrs")}
              description={t("reviews.mtNoPrsHint")}
              className="py-6"
            />
          ) : (
            <div>
              <Label htmlFor="pr-picker">{t("reviews.mtPrLabel")}</Label>
              <PrCombobox
                id="pr-picker"
                value={prRef}
                onChange={(v) => {
                  setPrRef(v);
                  setPickedPr(prItems.find((p) => prRefOf(p) === v) ?? null);
                }}
                options={prItems.map((p) => ({ ...p, value: prRefOf(p) }))}
                selected={selectedPr ? { ...selectedPr, value: prRefOf(selectedPr) } : null}
                onSearch={hasMore ? setPrTerm : undefined}
                searching={prSearch.isFetching}
              />
              {selectedPr && (
                <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-[var(--color-muted-foreground)]">
                  <code className="font-mono">{prRef}</code>
                  <a
                    href={safeHttpUrl(selectedPr.url)}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 underline hover:text-[var(--color-foreground)]"
                  >
                    {t("reviews.mtOpenPr")}
                    <ExternalLinkIcon aria-hidden className="size-3" />
                  </a>
                </p>
              )}
            </div>
          )}
        </div>
      )}
      <Button
        type="button"
        variant="link"
        size="sm"
        onClick={() => setManual((v) => !v)}
        className="self-start text-xs text-[var(--color-muted-foreground)]"
      >
        {manual ? t("reviews.mtBackToPicker") : t("reviews.mtManualLink")}
      </Button>
      <div className="flex items-center justify-between gap-3 rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)]/40 p-3">
        <Label htmlFor="post-toggle" className="cursor-pointer">
          {t("reviews.postComments")}
          <span className="block text-xs font-normal text-[var(--color-muted-foreground)]">
            {t("reviews.postCommentsHint")}
          </span>
        </Label>
        <Switch id="post-toggle" checked={post} onCheckedChange={setPost} />
      </div>
      {trigger.isError && (
        // The host refusing the call is usually a missing or expired token.
        <Callout tone="danger">
          <p>{(trigger.error as Error).message}</p>
          <p className="mt-1">
            {t("reviews.dialog.hostHint")}{" "}
            <Link href="/connections" className="font-medium underline underline-offset-2">
              {t("reviews.dialog.toConnections")}
            </Link>
          </p>
        </Callout>
      )}
      <DialogFooter className="gap-2">
        <Button type="button" variant="outline" onClick={onDone}>{t("common.cancel")}</Button>
        <Button type="submit" disabled={!ref} loading={trigger.isPending}>
          <SparklesIcon aria-hidden />
          {trigger.isPending ? t("reviews.queueingReview") : t("reviews.runReview")}
        </Button>
      </DialogFooter>
    </form>
  );
}
