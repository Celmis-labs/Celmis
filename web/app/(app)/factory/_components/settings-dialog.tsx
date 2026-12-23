"use client";

/**
 * The factory's settings behind one button, so the overview opens on the
 * work and not on configuration. What is inside (the engine for server runs, the policy)
 * draws itself only for who may change it.
 */

import { useState } from "react";
import { SettingsIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { useT } from "@/lib/i18n";

export function SettingsDialog({ children, defaultOpen = false }: {
  children: React.ReactNode;
  /** Open on arrival (`/factory?settings=1`, from a task stopped by its
   *  money limit). */
  defaultOpen?: boolean;
}) {
  const t = useT();
  const [open, setOpen] = useState(defaultOpen);
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <SettingsIcon aria-hidden className="size-4" />
        {t("factory.settings.open")}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{t("factory.settings.title")}</DialogTitle>
            <DialogDescription>{t("factory.settings.intro")}</DialogDescription>
          </DialogHeader>
          {open && children}
        </DialogContent>
      </Dialog>
    </>
  );
}
