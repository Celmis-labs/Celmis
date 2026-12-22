"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * The workspace's Software Factory switch (`PUT /api/factory/switch`).
 *
 * Drawn only for the people who give access (the workspace's owner, the
 * superadmin: `can_grant`). Switching off asks first, because it stops every
 * run in the workspace at once: what an agent wrote so far is pushed to its
 * `refs/celmis/…` ref, and no new task starts until it is switched on again.
 * Switching on asks nothing. The server decides again (403 for anybody else).
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { PowerIcon } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { factoryWriteApi } from "@/ee/factory/factory-api";
import { FACTORY_STATUS_KEY, type FactoryStatusDoc } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

export function WorkspaceSwitch({ status }: { status: FactoryStatusDoc }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const off = !!status.switched_off;

  const flip = useMutation({
    mutationFn: (on: boolean) => factoryWriteApi.setSwitch(token!, on),
    onSuccess: (_r, on) => {
      toast.success(t(on ? "factory.switch.onDone" : "factory.switch.offDone"));
      setConfirming(false);
      qc.invalidateQueries({ queryKey: FACTORY_STATUS_KEY });
      qc.invalidateQueries({ queryKey: ["factory-tasks"] });
    },
    // The server's sentence says more than ours could.
    onError: (e: Error) => toast.error(e.message || t("factory.switch.failed")),
  });

  if (!status.can_grant || !status.licensed) return null;
  if (off) {
    return (
      <Button variant="outline" onClick={() => flip.mutate(true)} loading={flip.isPending}>
        <PowerIcon aria-hidden className="size-4" />
        {t("factory.switch.on")}
      </Button>
    );
  }
  return (
    <>
      <Button variant="outline" onClick={() => setConfirming(true)}>
        <PowerIcon aria-hidden className="size-4" />
        {t("factory.switch.off")}
      </Button>
      <Dialog open={confirming} onOpenChange={setConfirming}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>{t("factory.switch.confirmTitle")}</DialogTitle>
            <DialogDescription>{t("factory.switch.confirmBody")}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setConfirming(false)}>
              {t("factory.switch.cancel")}
            </Button>
            <Button
              type="button"
              variant="destructive"
              onClick={() => flip.mutate(false)}
              loading={flip.isPending}
            >
              {t("factory.switch.confirm")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
