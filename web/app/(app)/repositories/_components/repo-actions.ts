"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { api, intelApi, type RepoOut } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

type Marks = {
  onChange: () => unknown;
  onIndexStart: (slug: string) => void;
  onIndexEnd: (slug: string) => void;
};

/** Clone and index one repository now. Same call, same toasts as the old row. */
export function useIndexNow({ onChange, onIndexStart, onIndexEnd }: Marks) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (slug: string) =>
      api<RepoOut>(`/api/repos/${slug}/index`, { method: "POST", token }),
    onMutate: (slug) => onIndexStart(slug),
    onSuccess: (updated, slug) => {
      // Patch the row into the list cache so the pill flips on the same tick;
      // the invalidate then brings the authoritative state. Relying on the
      // invalidate alone left the pill stale whenever the refetch raced the
      // response.
      qc.setQueryData<RepoOut[]>(["repos"], (old) =>
        old?.map((r) => (r.slug === slug ? { ...r, ...updated } : r)));
      toast.success(t("repositories.indexedSuccess"));
      void onChange();
    },
    onError: (e: Error) => toast.error(t("repositories.indexFailed", { message: e.message })),
    onSettled: (_d, _e, slug) => onIndexEnd(slug),
  });
}

/** Remove a repository from the workspace. `purge` also deletes the clone,
 *  graph, vectors, memberships and review history; without it the disk and the
 *  vectors are left alone — two different outcomes with two confirmations. */
export function useRemoveRepo(onChange: () => unknown) {
  const token = useToken();
  const t = useT();
  return useMutation({
    mutationFn: async ({ slug, purge }: { slug: string; purge: boolean }) =>
      api<void | Record<string, unknown>>(
        `/api/repos/${slug}${purge ? "?purge=true" : ""}`,
        { method: "DELETE", token },
      ),
    onSuccess: (result, { purge }) => {
      if (purge && result && typeof result === "object") {
        const r = result as {
          qdrant_points_deleted: number;
          disk_bytes_freed: number;
          group_memberships_removed: number;
          errors: string[];
        };
        const mb = (r.disk_bytes_freed / (1024 * 1024)).toFixed(1);
        toast.success(
          t("repositories.purgedSuccess", { mb, points: r.qdrant_points_deleted }) +
          (r.errors?.length ? t("repositories.purgedErrors", { count: r.errors.length }) : ""),
        );
      } else {
        toast.success(t("repositories.removedLightweight"));
      }
      void onChange();
    },
    onError: (e: Error) => toast.error(t("repositories.removeFailed", { message: e.message })),
  });
}

/** Per-repository auto-review: the call the Review runs page makes for it
 *  (`PATCH /api/repos/{slug}/auto-review`, polling), so the switch means the
 *  same thing wherever it is flipped. */
export function useAutoReview() {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ slug, enabled }: { slug: string; enabled: boolean }) =>
      api<RepoOut>(`/api/repos/${slug}/auto-review`, {
        method: "PATCH",
        token,
        json: { enabled, mode: "polling" },
      }),
    onSuccess: (updated, { slug, enabled }) => {
      toast.success(t(enabled ? "reviews.autoReviewEnabled" : "reviews.autoReviewDisabled"));
      // Only the two fields the answer is about: the PATCH response carries
      // none of the index or freshness fields, and spreading it would blank them.
      qc.setQueryData<RepoOut[]>(["repos"], (old) =>
        old?.map((r) => (r.slug === slug
          ? { ...r, auto_review_enabled: updated.auto_review_enabled, auto_review_mode: updated.auto_review_mode }
          : r)));
      void qc.invalidateQueries({ queryKey: ["repos"] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
}

export function useRebuildOwnership() {
  const token = useToken();
  const t = useT();
  return useMutation({
    mutationFn: async (slug: string) => intelApi.rebuildOwnership(token!, slug, 90),
    onSuccess: (r) =>
      toast.success(t("repositories.ownershipRebuilt", { snapshot: r.snapshot_id.slice(0, 8) })),
    onError: (e: Error) =>
      toast.error(t("repositories.ownershipRebuildFailed", { message: e.message })),
  });
}

/** Ask the remote whether the branch moved (and re-index if it did). */
export function useCheckFreshness() {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (slug: string) =>
      api<{ state: string; reindex_queued: boolean; detail?: string | null }>(
        `/api/repos/${slug}/check-freshness`, { method: "POST", token: token! }),
    onSuccess: (r) => {
      if (r.state === "behind") toast.success(t("freshness.toastBehind"));
      else if (r.state === "up_to_date") toast.info(t("freshness.toastUpToDate"));
      else if (r.state === "unreachable") toast.error(t("freshness.toastUnreachable"));
      else if (r.state === "not_applicable") toast.info(t("repositories.checkNotApplicable"));
      else toast.info(t("freshness.toastNeverIndexed"));
      void qc.invalidateQueries({ queryKey: ["repos"] });
    },
    onError: (e: unknown) =>
      toast.error(e instanceof Error ? e.message : t("freshness.toastUnreachable")),
  });
}
