"use client";

// Page-local: the "Workspace" block at the foot of Members (name, your role, delete).

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Trash2Icon } from "lucide-react";
import { toast } from "sonner";

import { workspacesApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { roleLabel } from "@/lib/roles";
import { useToken } from "@/lib/use-token";
import { invalidateWorkspaceLists } from "@/lib/workspace-cache";
import { Button } from "@/components/ui/button";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { KeyValueList } from "@/components/ui/key-value";
import { useActiveWorkspace } from "./use-active-workspace";

/**
 * What this workspace is called and what the person is in it, and, for its
 * owner or the superadmin, the one way to delete it: a secondary button, then
 * a confirmation that asks for the name to be typed. The identifier the
 * workspace is stored under is not shown.
 */
export function WorkspaceSection({ active }: { active: ReturnType<typeof useActiveWorkspace> }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const { ws, canDelete } = active;

  const del = useMutation({
    mutationFn: () => workspacesApi.remove(token!, ws!.id),
    onSuccess: () => {
      invalidateWorkspaceLists(qc);
      toast.success(t("admin.workspaces.workspaceDeleted"));
    },
    onError: (e) => toast.error(t("admin.workspaces.error", { message: (e as Error).message })),
  });

  if (!ws) return null;
  return (
    <section
      aria-labelledby="workspace-section-title"
      className="space-y-3 rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-4"
    >
      <h2 id="workspace-section-title" className="text-sm font-semibold">
        {t("admin.workspaces.workspaceHeading")}
      </h2>
      <KeyValueList
        items={[
          { key: t("admin.workspaces.nameLabel"), value: ws.name },
          ...(ws.role ? [{ key: t("admin.workspaces.yourRoleLabel"), value: roleLabel(t, ws.role) }] : []),
        ]}
      />
      {canDelete && (
        <div className="flex flex-wrap items-center gap-3 border-t border-[var(--color-border)] pt-3">
          <Button
            variant="outline"
            loading={del.isPending}
            onClick={async () => {
              const ok = await confirm({
                title: t("admin.workspaces.deleteConfirm", { name: ws.name }),
                description: t("admin.workspaces.deleteDescription"),
                subject: ws.name,
                typedConfirmation: ws.name,
                confirmLabel: t("common.delete"),
                danger: true,
              });
              if (ok) del.mutate();
            }}
          >
            <Trash2Icon aria-hidden />
            {t("admin.workspaces.deleteWorkspace")}
          </Button>
        </div>
      )}
      {dialog}
    </section>
  );
}
