"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { CircleAlertIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import {
  interceptedDestination, isApplePlatform, obscuredScrollDelta, pluralKeys, saveBarScrollPadding,
  shortcutLabel, shortcutSaves,
} from "@/components/ui/save-bar-logic";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * Asks before a page with unsaved changes is left.
 *
 * Covers what the platform and the DOM allow in the App Router, which has no
 * route-change events a page can cancel:
 *   - closing or reloading the tab, or typing another address: the browser's
 *     own prompt (`beforeunload`);
 *   - following an ordinary link inside the app (the sidebar, breadcrumbs, a
 *     card): the click is held back in the capture phase and the person is
 *     asked, in the app's own dialog; "Leave" then navigates with the router.
 * Not covered, and so not asked about: the browser's Back and Forward buttons
 * and `router.push` called from code. A page that navigates from code after
 * a save is unaffected; one that wants to guard a button of its own checks
 * `dirty` itself.
 */
export function useLeaveGuard(active: boolean): {
  pending: string | null;
  stay: () => void;
  leave: () => void;
} {
  const router = useRouter();
  const [pending, setPending] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!active) return;
    const onUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      // Chrome shows its prompt only for a non-empty returnValue.
      e.returnValue = "";
    };
    const onClick = (e: MouseEvent) => {
      const el = e.target instanceof Element ? e.target.closest<HTMLAnchorElement>("a[href]") : null;
      if (!el) return;
      const dest = interceptedDestination(
        e,
        { href: el.href, target: el.target, hasDownload: el.hasAttribute("download") },
        window.location,
      );
      if (!dest) return;
      e.preventDefault();
      e.stopPropagation();
      setPending(dest);
    };
    window.addEventListener("beforeunload", onUnload);
    // Capture, on the document: it runs before React's own handlers, so the
    // Link under the click never sees it.
    document.addEventListener("click", onClick, true);
    return () => {
      window.removeEventListener("beforeunload", onUnload);
      document.removeEventListener("click", onClick, true);
    };
  }, [active]);

  return {
    pending,
    stay: () => setPending(null),
    leave: () => {
      const dest = pending;
      setPending(null);
      if (dest) router.push(dest);
    },
  };
}

const noop = () => () => {};
function usePlatform(): "mac" | "other" {
  return React.useSyncExternalStore(
    noop,
    () => (isApplePlatform(navigator.platform) ? "mac" : "other"),
    () => "other",
  );
}

/**
 * Sticky at the bottom of the content column, there only while the form has
 * unsaved changes: "3 unsaved changes", Discard, Save with its shortcut.
 * One per page. It also owns the shortcut (Cmd+S / Ctrl+S) and the leave
 * guard (`useLeaveGuard`), so a page that mounts it gets both.
 *
 * `dirty` is the number of changed fields (`countChanges` makes it). It
 * stays on screen while `saving` or when there is an `error` to show, so the
 * bar does not vanish under a failed save.
 */
export function SaveBar({
  dirty, onSave, onDiscard, saving = false, error, sticky = true, passive = false, platform,
  className,
}: {
  dirty: number;
  onSave: () => void;
  onDiscard: () => void;
  saving?: boolean;
  /** Why the last save failed, in a sentence. */
  error?: React.ReactNode;
  /** `false` lays the bar in the flow, for a gallery. */
  sticky?: boolean;
  /** No shortcut and no leave guard: the bar only draws. For a gallery. */
  passive?: boolean;
  /** Force the shortcut hint (for a gallery); detected from the browser otherwise. */
  platform?: "mac" | "other";
  className?: string;
}) {
  const { t, locale } = useI18n();
  const detected = usePlatform();
  const visible = dirty > 0 || saving || !!error;
  const guard = useLeaveGuard(!passive && dirty > 0);

  React.useEffect(() => {
    if (passive) return;
    const onKey = (e: KeyboardEvent) => {
      if (shortcutSaves(e, { dirty, saving })) {
        e.preventDefault();
        onSave();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [passive, dirty, saving, onSave]);

  // A sticky bar covers the bottom of the page, so a field focused by Tab
  // could land under it (WCAG 2.4.11). While it is shown, the document keeps
  // that strip clear: its height is published as `--save-bar-height` and
  // `scroll-padding-bottom` makes the browser stop above it when it scrolls a
  // focused control into view. Where a browser ignores scroll padding for
  // focus, or focus does not scroll at all, a focus listener moves the page
  // by what is still covered. Both are put back when the bar goes.
  const bar = React.useRef<HTMLDivElement>(null);
  const reserves = visible && sticky;
  React.useEffect(() => {
    const el = bar.current;
    if (!reserves || !el) return;
    const root = document.documentElement;
    const before = {
      height: root.style.getPropertyValue("--save-bar-height"),
      padding: root.style.scrollPaddingBottom,
    };
    const measure = () => {
      const height = el.getBoundingClientRect().height;
      const offset = Number.parseFloat(window.getComputedStyle(el).bottom);
      root.style.setProperty("--save-bar-height", `${Math.ceil(height)}px`);
      root.style.scrollPaddingBottom = `${saveBarScrollPadding(height, offset)}px`;
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(el);
    let frame = 0;
    const onFocus = (e: FocusEvent) => {
      const target = e.target;
      if (!(target instanceof HTMLElement) || el.contains(target)) return;
      // A dialog or a menu is drawn above the bar, and the page under it does
      // not scroll.
      if (target.closest('[role="dialog"], [role="alertdialog"], [data-radix-popper-content-wrapper]')) return;
      cancelAnimationFrame(frame);
      // After the browser's own scroll into view.
      frame = requestAnimationFrame(() => {
        const delta = obscuredScrollDelta(target.getBoundingClientRect(), el.getBoundingClientRect());
        if (delta > 0) window.scrollBy({ top: delta });
      });
    };
    document.addEventListener("focusin", onFocus);
    return () => {
      cancelAnimationFrame(frame);
      observer?.disconnect();
      document.removeEventListener("focusin", onFocus);
      if (before.height) root.style.setProperty("--save-bar-height", before.height);
      else root.style.removeProperty("--save-bar-height");
      root.style.scrollPaddingBottom = before.padding;
    };
  }, [reserves]);

  let count = String(dirty);
  for (const key of pluralKeys("ui.forms.saveBar.unsaved", dirty, locale)) {
    const text = t(key, { count: dirty });
    if (text !== key) {
      count = text;
      break;
    }
  }

  return (
    <>
      {visible && (
        <div
          ref={bar}
          role="region"
          aria-label={t("ui.forms.saveBar.label")}
          className={cn(
            sticky && "sticky bottom-3 z-20",
            "max-md:clear-agent-launcher",
            className,
          )}
        >
          <div className="flex min-h-14 flex-wrap items-center justify-between gap-x-3 gap-y-2 rounded-xl border border-[var(--color-border-strong)] bg-[var(--color-popover)] px-3 py-2 shadow-[var(--shadow-md)] sm:px-4">
            <div className="min-w-0 flex-1 basis-40 text-sm">
              {error ? (
                <p role="alert" className="flex items-start gap-1.5 text-[var(--color-destructive)]">
                  <CircleAlertIcon aria-hidden className="mt-0.5 size-4 shrink-0" />
                  <span className="min-w-0">{error}</span>
                </p>
              ) : (
                // The live copy of the count is below, outside the bar, so it
                // is on the page before the bar appears and its first value is
                // spoken too; this one is for the eye.
                <p aria-hidden={passive ? undefined : true} className="font-medium tabular-nums">{count}</p>
              )}
            </div>
            <div className="ml-auto flex shrink-0 items-center gap-2">
              <Button type="button" variant="ghost" onClick={onDiscard} disabled={saving}>
                {t("ui.forms.saveBar.discard")}
              </Button>
              <Button type="button" onClick={onSave} loading={saving} disabled={dirty === 0}>
                {t("ui.forms.saveBar.save")}
                <kbd
                  aria-hidden
                  className="ml-1 hidden rounded border border-current/30 px-1 font-sans text-2xs font-normal opacity-80 sm:inline"
                >
                  {shortcutLabel(platform ?? detected)}
                </kbd>
              </Button>
            </div>
          </div>
        </div>
      )}
      {!passive && (
        <span role="status" className="sr-only">{visible && !error ? count : ""}</span>
      )}
      <ConfirmDialog
        open={guard.pending !== null}
        options={{
          title: t("ui.forms.saveBar.leaveTitle"),
          description: t("ui.forms.saveBar.leaveBody"),
          confirmLabel: t("ui.forms.saveBar.leave"),
          danger: true,
        }}
        onConfirm={guard.leave}
        onCancel={guard.stay}
      />
    </>
  );
}
