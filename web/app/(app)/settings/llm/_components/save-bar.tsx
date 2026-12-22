"use client";

// Page-local until the shared SaveBar (F3) lands; replace then.

import { Button } from "@/components/ui/button";
import { useT } from "@/lib/i18n";

/**
 * The one Save of a tab. Appears only while something is unsaved, sticks to
 * the bottom of the content area, and announces itself to screen readers.
 */
export function SaveBar({
  dirty, saving, canSave, count, onSave, onDiscard, note,
}: {
  dirty: boolean;
  saving: boolean;
  /** False while a draft is invalid. */
  canSave: boolean;
  count: number;
  onSave: () => void;
  onDiscard: () => void;
  note?: React.ReactNode;
}) {
  const t = useT();
  // No wrapper around the bar: a sticky element only travels inside its
  // parent, so the bar must be a child of the whole panel. A wrapper as tall
  // as the bar left it nowhere to stick. The announcement lives in its own
  // region, present before there is anything to say.
  return (
    <>
      <p aria-live="polite" className="sr-only">
        {dirty ? t("settings.llm.hub.saveBar.unsaved", { count }) : ""}
      </p>
      {dirty && (
        // clear-agent-launcher: the floating assistant sits in the bottom-right
        // corner, where Save is.
        <div className="clear-agent-launcher sticky bottom-0 z-20 -mx-4 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--color-border-strong)] bg-[var(--color-card)] py-3 pl-4 shadow-[var(--shadow-md)] sm:-mx-8 sm:pl-8">
          <div className="min-w-0 text-sm">
            <span className="font-medium">{t("settings.llm.hub.saveBar.unsaved", { count })}</span>
            {note ? <span className="ml-2 text-xs text-[var(--color-destructive)]">{note}</span> : null}
          </div>
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={onDiscard} disabled={saving}>
              {t("settings.llm.hub.saveBar.discard")}
            </Button>
            <Button onClick={onSave} loading={saving} disabled={!canSave}>
              {t("settings.llm.hub.saveBar.save")}
            </Button>
          </div>
        </div>
      )}
    </>
  );
}
