"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { pullRequestsApi, type ReviewedPullRequest } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

/** Pause or resume a pull request's automatic reviews. Resume also queues the
 *  review of every push that was skipped meanwhile (the server does that). */
export function usePauseChange() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (pr: Pick<ReviewedPullRequest, "id" | "review_paused">) => (pr.review_paused
      ? pullRequestsApi.resume(token!, pr.id)
      : pullRequestsApi.pause(token!, pr.id)),
    onSuccess: (_data, pr) => {
      toast.success(pr.review_paused ? t("prs.pause.resumed") : t("prs.pause.paused"));
      qc.invalidateQueries({ queryKey: ["pull-requests"] });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : String(err)),
  });
}
