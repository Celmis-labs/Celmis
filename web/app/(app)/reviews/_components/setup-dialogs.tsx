"use client";

/**
 * The two setup blocks the Runs page used to carry as cards — the auto-review
 * switch per repository, and the webhook setup for each code host — now one
 * step away in the page's menu instead of on the page. Both are moving: the
 * switch to Repositories, the webhook setup to Connections. Until those pages
 * have them, they stay reachable from here, with a link to where they are
 * going.
 */

import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { api, type RepoOut } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { settingsHref } from "@/lib/review-settings-routes";
import { useToken } from "@/lib/use-token";
import { WebhookSetup } from "@/components/webhook-setup";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { restoreFocus } from "./run-helpers";

function AutoReviewList() {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });

  const toggle = useMutation({
    mutationFn: ({ repo, enabled }: { repo: RepoOut; enabled: boolean }) =>
      api<RepoOut>(`/api/repos/${repo.slug}/auto-review`, {
        method: "PATCH",
        token,
        json: { enabled, mode: "polling" },
      }),
    onSuccess: (_d, { enabled }) => {
      toast.success(t(enabled ? "reviews.autoReviewEnabled" : "reviews.autoReviewDisabled"));
      qc.invalidateQueries({ queryKey: ["repos"] });
    },
    onError: (e: Error) => toast.error(e.message),
  });

  if (repos.isPending) return <Skeleton className="h-16 w-full" />;
  if ((repos.data?.length ?? 0) === 0) {
    return (
      <EmptyState
        title={t("reviews.autoReviewEmpty")}
        className="py-6"
      />
    );
  }
  return (
    <ul className="-mx-2 flex flex-col">
      {(repos.data ?? []).map((repo) => (
        <li key={repo.slug} className="flex min-h-11 items-center justify-between gap-3 rounded-md px-2 py-1.5 transition-colors hover:bg-[var(--color-accent)]/60 sm:min-h-0">
          <div className="min-w-0">
            <div className="truncate text-sm font-medium">{repo.full_name}</div>
            <div className="text-xs text-[var(--color-muted-foreground)]">
              {t("reviews.pollingMode")}
            </div>
            {repo.target_branches != null && (
              <div className="text-xs text-[var(--color-muted-foreground)]">
                {repo.target_branches.length === 0
                  ? t("reviews.targetsAll")
                  : t("reviews.targetsOnly", { branches: repo.target_branches.join(", ") })}
                {" · "}
                {t(repo.target_branches_source === "repo" ? "reviews.targetsFromRepo" : repo.target_branches_source === "workspace" ? "reviews.targetsFromWorkspace" : "reviews.targetsFromDefault")}
                {" · "}
                <Link
                  href={settingsHref({ repo: repo.slug })}
                  className="underline underline-offset-2 hover:text-[var(--color-foreground)]"
                >
                  {t("reviews.targetsEdit")}
                </Link>
              </div>
            )}
          </div>
          {/* The pill is 20px, so ::after carries the 44px tap target without
              resizing it. The row is min-h-11 to match, so two rows' tap
              areas never touch — a stray tap must not arm auto-review on the
              neighbouring repo. */}
          <Switch
            checked={repo.auto_review_enabled}
            disabled={toggle.isPending}
            onCheckedChange={(v) => toggle.mutate({ repo, enabled: v })}
            aria-label={t("reviews.autoReviewFor", { repo: repo.full_name || repo.slug })}
          />
        </li>
      ))}
    </ul>
  );
}

export function AutoReviewDialog({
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
          <DialogTitle>{t("reviews.autoReviewTitle")}</DialogTitle>
          <DialogDescription>{t("reviews.autoReviewDescription")}</DialogDescription>
        </DialogHeader>
        <AutoReviewList />
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t("reviews.runs.autoReviewMoves")}{" "}
          <Link href="/repositories" className="underline underline-offset-2 hover:text-[var(--color-foreground)]">
            {t("reviews.runs.toRepositories")}
          </Link>
        </p>
      </DialogContent>
    </Dialog>
  );
}

export function WebhookDialog({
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
      <DialogContent className="max-w-3xl" onCloseAutoFocus={restoreFocus(returnFocusTo)}>
        <DialogHeader>
          <DialogTitle>{t("reviews.runs.webhookTitle")}</DialogTitle>
          <DialogDescription>
            {t("reviews.runs.webhookMoves")}{" "}
            <Link href="/connections" className="underline underline-offset-2 hover:text-[var(--color-foreground)]">
              {t("reviews.runs.toConnections")}
            </Link>
          </DialogDescription>
        </DialogHeader>
        <WebhookSetup />
      </DialogContent>
    </Dialog>
  );
}
