"use client";

// Page-local until the shared SaveBar (F3) lands; replace then.

import { useEffect, useRef } from "react";

import { Button } from "@/components/ui/button";
import { useT } from "@/lib/i18n";

import { setStickyBarHeight } from "./a11y-keys";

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
  const barRef = useRef<HTMLDivElement>(null);
  const liveRef = useRef<HTMLParagraphElement>(null);
  // Whether the keyboard was last inside the bar: a blur to nowhere (the
  // button went busy) still counts, a move to another control does not.
  const focusInside = useRef(false);

  // While the bar is up, the page keeps its height clear at the bottom, so a
  // field reached with Tab scrolls to above the bar and not under it.
  useEffect(() => {
    if (!dirty) return;
    const el = barRef.current;
    if (!el) return;
    const key = Symbol("save-bar");
    const update = () => setStickyBarHeight(key, el.offsetHeight);
    update();
    const ro = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    ro?.observe(el);
    return () => {
      ro?.disconnect();
      setStickyBarHeight(key, null);
    };
  }, [dirty]);

  // Save or Discard removes the bar, and the button that had focus with it:
  // hand focus to this tab's own tab rather than drop it on the page.
  useEffect(() => {
    if (dirty || !focusInside.current) return;
    focusInside.current = false;
    const active = document.activeElement;
    if (active && active !== document.body) return;
    const panel = liveRef.current?.closest<HTMLElement>('[role="tabpanel"]');
    const tabId = panel?.getAttribute("aria-labelledby");
    if (tabId) document.getElementById(tabId)?.focus();
  }, [dirty]);

  // No wrapper around the bar: a sticky element only travels inside its
  // parent, so the bar must be a child of the whole panel. A wrapper as tall
  // as the bar left it nowhere to stick. The announcement lives in its own
  // region, present before there is anything to say; it carries the reason
  // Save is unavailable too, which the bar shows beside the count.
  return (
    <>
      <p ref={liveRef} aria-live="polite" className="sr-only">
        {dirty ? (
          <>
            {t("settings.llm.hub.saveBar.unsaved", { count })}
            {note ? <> {note}</> : null}
          </>
        ) : ""}
      </p>
      {dirty && (
        // clear-agent-launcher: the floating assistant sits in the bottom-right
        // corner, where Save is.
        <div
          ref={barRef}
          role="region"
          aria-label={t("ui.forms.saveBar.label")}
          onFocus={() => { focusInside.current = true; }}
          onBlur={(e) => {
            const to = e.relatedTarget as Node | null;
            if (to && !e.currentTarget.contains(to)) focusInside.current = false;
          }}
          className="clear-agent-launcher sticky bottom-0 z-20 -mx-4 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--color-border-strong)] bg-[var(--color-card)] py-3 pl-4 shadow-[var(--shadow-md)] sm:-mx-8 sm:pl-8"
        >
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
