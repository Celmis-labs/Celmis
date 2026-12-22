"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * The person's own live runners in the active workspace
 * (`GET /api/factory/runner/runners`), each with Revoke
 * (`POST /api/factory/runner/runners/{id}/revoke`): the runner claims nothing
 * more and the runs it holds are cancelled.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LaptopIcon } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Card, CardContent } from "@/components/ui/card";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { factoryWriteApi } from "@/ee/factory/factory-api";
import { formatDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

const KEY = ["factory-my-runners"] as const;

export function MyRunners() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const runners = useQuery({
    queryKey: KEY,
    queryFn: () => factoryWriteApi.myRunners(token!),
    enabled: !!token,
  });
  const revoke = useMutation({
    mutationFn: (id: string) => factoryWriteApi.revokeRunner(token!, id),
    onSuccess: () => {
      toast.success(t("factory.runner.list.revoked"));
      void qc.invalidateQueries({ queryKey: KEY });
    },
    onError: (err) => toast.error(err.message || t("factory.runner.list.revokeFailed")),
  });

  const rows = runners.data?.runners ?? [];
  return (
    <Card>
      <CardContent className="pt-5 sm:pt-6">
        {runners.isPending ? (
          <SkeletonRows rows={3} />
        ) : runners.isError ? (
          <Callout tone="danger">{runners.error.message || t("factory.loadFailed")}</Callout>
        ) : rows.length === 0 ? (
          <EmptyState
            icon={LaptopIcon}
            title={t("factory.runner.list.emptyTitle")}
            description={t("factory.runner.list.emptyBody")}
          />
        ) : (
          <Table>
            <THead>
              <TR>
                <TH>{t("factory.runner.list.name")}</TH>
                <TH className="hidden md:table-cell">{t("factory.col.repos")}</TH>
                <TH className="hidden md:table-cell">{t("factory.runner.list.lastSeen")}</TH>
                <TH />
              </TR>
            </THead>
            <TBody>
              {rows.map((r) => (
                <TR key={r.id}>
                  <TD>
                    <div className="font-medium">{r.name || "—"}</div>
                    <div className="text-xs text-[var(--color-muted-foreground)]">
                      {[r.os, r.engines.join(", ")].filter(Boolean).join(" · ") || "—"}
                    </div>
                    {/* Two runners from one machine share a name: the id's start
                        and when each was registered tell them apart. */}
                    <div className="text-xs text-[var(--color-muted-foreground)]">
                      <span className="font-mono">{r.id.slice(0, 8)}</span>
                      {r.created_at && ` · ${t("factory.runner.list.registered", { date: formatDateTime(r.created_at) })}`}
                    </div>
                  </TD>
                  <TD className="hidden text-[var(--color-muted-foreground)] md:table-cell">
                    {r.repo_slugs.join(", ") || "—"}
                  </TD>
                  <TD className="hidden whitespace-nowrap text-[var(--color-muted-foreground)] md:table-cell">
                    {r.last_seen_at ? formatDateTime(r.last_seen_at) : t("factory.runner.list.never")}
                  </TD>
                  <TD className="text-right">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={revoke.isPending}
                      onClick={async () => {
                        if (await confirm({
                          title: t("factory.runner.list.revokeTitle", { name: r.name || "—" }),
                          description: t("factory.runner.list.revokeBody"),
                          confirmLabel: t("factory.runner.list.revoke"),
                          danger: true,
                        })) revoke.mutate(r.id);
                      }}
                    >
                      {t("factory.runner.list.revoke")}
                    </Button>
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
        {dialog}
      </CardContent>
    </Card>
  );
}
