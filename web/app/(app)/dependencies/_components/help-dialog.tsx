// Page-local: no shared component for this yet.
"use client";

import { Callout } from "@/components/ui/callout";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { useT } from "@/lib/i18n";

/** The walkthrough: how the audit works, where its facts come from and what
 *  "Fix from here" hands over. Opened from the header's "⋯" menu. */
export function HelpDialog({
  open, onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useT();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="md" className="flex flex-col">
        <DialogHeader className="text-left">
          <DialogTitle>{t("deps.helpTitle")}</DialogTitle>
          <DialogDescription>{t("deps.helpIntro")}</DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <Callout tone="info">{t("deps.engineNote")}</Callout>
          <ol className="list-decimal space-y-1.5 pl-5 text-xs text-[var(--color-muted-foreground)]">
            <li>{t("deps.helpS1")}</li>
            <li>{t("deps.helpS2")}</li>
            <li>{t("deps.helpS3")}</li>
            <li>{t("deps.helpS4")}</li>
            <li>{t("deps.helpS5")}</li>
          </ol>
          <div>
            <div className="mb-1 font-medium">{t("deps.helpEngineTitle")}</div>
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("deps.helpEngineBody")}</p>
          </div>
          <div>
            <div className="mb-1 font-medium">{t("deps.helpFixTitle")}</div>
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("deps.helpFixBody")}</p>
          </div>
          {/* Same sentence as the run dialog — this is where people look when
              the findings disagree with the code they just fixed. */}
          <div>
            <div className="mb-1 font-medium">{t("deps.helpBranchTitle")}</div>
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("deps.helpBranchBody")}</p>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
