"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Loader2Icon } from "lucide-react";
import { toast } from "sonner";

import { api, branchesApi, type RepoOut } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { BranchCombobox, toBranchResult } from "@/components/branch-combobox";

/**
 * Change the branch a repository is cloned and indexed from.
 *
 * The branch list comes from the provider (GET /api/repos/{slug}/branches), a
 * real API round-trip, so it is only fetched once the picker is opened — never
 * for every row. The combobox searches the server's full listing, not just its
 * first page. The saved branch stays the shown value even when the listing
 * fails to load: opening the editor must never be able to reset the
 * repository to its default branch on its own.
 */
export function BranchEditor({
  repo, onChange, onClose, defaultOpen = false, className,
}: {
  repo: RepoOut;
  onChange: () => unknown;
  onClose?: () => void;
  defaultOpen?: boolean;
  className?: string;
}) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();

  const save = useMutation({
    mutationFn: async (branch: string) =>
      api<RepoOut>(`/api/repos/${repo.slug}/branch`, {
        method: "PATCH",
        token,
        json: { branch: branch || null },
      }),
    onSuccess: (updated) => {
      qc.setQueryData<RepoOut[]>(["repos"], (old) =>
        old?.map((r) => (r.slug === repo.slug ? { ...r, ...updated } : r)));
      onClose?.();
      // The local clone still holds the OLD ref until the next index run —
      // say so, otherwise the next Q&A answer silently comes from stale code.
      toast.success(
        t("repositories.branchChanged", {
          branch: updated.branch || t("repositories.branchDefault"),
        }),
        { description: t("repositories.branchReindexHint") },
      );
      void onChange();
    },
    onError: (e: Error) => toast.error(t("repositories.branchChangeFailed", { message: e.message })),
  });

  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <BranchCombobox
        value={repo.branch ?? ""}
        onChange={(v) => save.mutate(v)}
        search={(q) => branchesApi.forRepo(token!, repo.slug, q).then(toBranchResult)}
        queryKey={["repo-branches", repo.slug]}
        leadingOptions={[{ value: "", label: t("repositories.branchDefault") }]}
        disabled={save.isPending || !token}
        defaultOpen={defaultOpen}
        onClose={() => { if (!save.isPending) onClose?.(); }}
        ariaLabel={t("repositories.branchChangeTitle")}
        className={className ?? "h-9 max-w-[16rem] rounded border-[var(--color-input)] px-2 text-sm sm:h-8 sm:text-xs"}
      />
      {save.isPending && <Loader2Icon aria-hidden className="size-3 animate-spin" />}
    </span>
  );
}
