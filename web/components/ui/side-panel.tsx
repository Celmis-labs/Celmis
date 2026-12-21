"use client";

/**
 * SidePanel: look at one row's detail without losing the list.
 *
 * A panel on the right edge, up to 480px wide, over the page. Non-modal from
 * 768px: the list beside it keeps working (no overlay, no focus trap), so a
 * person can click or arrow down the list and the panel follows. Below 768px
 * it is a full-screen sheet with the footer fixed at the bottom, and there it
 * is modal: nothing under the sheet can be seen, so the page is made `inert`
 * (the toasts excepted) and Tab cycles inside the panel.
 *
 *   header   title, an optional StatusPill, previous / next, close
 *   body     scrolls; shows `children`, or a skeleton, an error or a
 *            not-found message according to `state`
 *   footer   the panel's primary action, when there is one
 *
 * Esc closes and puts focus back where it was. Left / Right call
 * `onPrevious` / `onNext` unless the person is typing or a widget in the
 * panel wants the arrows. The open row's id belongs in the URL: see
 * `useUrlParam` in `@/lib/use-url-filters`.
 */

import * as React from "react";
import { ChevronLeftIcon, ChevronRightIcon, XIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n";
import { Skeleton } from "./skeleton";
import { useIsDesktop } from "@/lib/use-media-query";
import { ARROW_WIDGETS, inertTargets, panelKeyAction, pickReturnTarget, trapTabTarget } from "./side-panel-logic";

/** The toaster's live region: it stays usable over a modal panel, so a
 *  "Saved" is still read out and can still be dismissed. */
const STAYS_LIVE = "[data-react-aria-top-layer],[data-sonner-toaster]";

const CONTROLS =
  'a[href],button:not([disabled]),input:not([disabled]):not([type="hidden"]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"]),[contenteditable="true"]';

/** The panel's own controls that Tab can reach, in order. */
function tabbable(panel: HTMLElement): HTMLElement[] {
  return Array.from(panel.querySelectorAll<HTMLElement>(CONTROLS)).filter(
    (el) => !el.closest("[inert]") && el.getClientRects().length > 0,
  );
}

export type SidePanelState = "ready" | "loading" | "error" | "notFound";

export function SidePanel({
  open,
  onClose,
  title,
  status,
  footer,
  children,
  state = "ready",
  errorContent,
  notFoundContent,
  onPrevious,
  onNext,
  returnFocusRef,
  placement = "overlay",
  className,
}: {
  open: boolean;
  onClose: () => void;
  title: React.ReactNode;
  /** A StatusPill next to the title. */
  status?: React.ReactNode;
  footer?: React.ReactNode;
  children?: React.ReactNode;
  state?: SidePanelState;
  /** Replaces the default error text (an ErrorState with a retry). */
  errorContent?: React.ReactNode;
  notFoundContent?: React.ReactNode;
  /** Present: the previous / next buttons show and Left / Right call them. */
  onPrevious?: () => void;
  onNext?: () => void;
  /** Where focus goes on close; the element that was focused when it opened
   *  when not given. */
  returnFocusRef?: React.RefObject<HTMLElement | null>;
  /** "inline" lays the panel out in the flow of the page, without the key
   *  handling or the focus move: for showing its states side by side. */
  placement?: "overlay" | "inline";
  className?: string;
}) {
  const t = useT();
  const titleId = React.useId();
  const panelRef = React.useRef<HTMLElement>(null);
  const handlers = React.useRef({ onClose, onPrevious, onNext });
  React.useEffect(() => {
    handlers.current = { onClose, onPrevious, onNext };
  });

  const inline = placement === "inline";
  // Below 768px the sheet covers the whole page, so it is modal there.
  const modal = !useIsDesktop(true) && !inline;

  React.useEffect(() => {
    if (!open || inline) return;
    const opener = document.activeElement as HTMLElement | null;
    const panel = panelRef.current;
    // Read the opener before the page goes inert: an inert element loses focus.
    const madeInert: Element[] = [];
    if (modal && panel) {
      const keep = [panel, ...Array.from(document.querySelectorAll(STAYS_LIVE))];
      for (const el of inertTargets<Element>(document.body, keep)) {
        if (el.hasAttribute("inert")) continue;
        el.setAttribute("inert", "");
        madeInert.push(el);
      }
    }
    panel?.focus({ preventScroll: true });
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (modal && panel && e.key === "Tab" && !e.defaultPrevented && (target === panel || panel.contains(target))) {
        const to = trapTabTarget(tabbable(panel), document.activeElement as HTMLElement | null, e.shiftKey, panel);
        if (to) {
          e.preventDefault();
          to.focus();
        }
        return;
      }
      const action = panelKeyAction({
        key: e.key,
        shiftKey: e.shiftKey,
        ctrlKey: e.ctrlKey,
        metaKey: e.metaKey,
        altKey: e.altKey,
        defaultPrevented: e.defaultPrevented,
        target,
        inArrowWidget: Boolean(target?.closest?.(ARROW_WIDGETS)),
      });
      if (!action) return;
      const h = handlers.current;
      if (action === "close") h.onClose();
      else if (action === "previous" && h.onPrevious) {
        e.preventDefault();
        h.onPrevious();
      } else if (action === "next" && h.onNext) {
        e.preventDefault();
        h.onNext();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      // Give the page back before focus returns to it.
      for (const el of madeInert) el.removeAttribute("inert");
      // Read the named element now, not at open: its row may have re-rendered.
      // eslint-disable-next-line react-hooks/exhaustive-deps
      pickReturnTarget(returnFocusRef?.current, opener, document.body)?.focus({ preventScroll: true });
    };
  }, [open, inline, modal, returnFocusRef]);

  if (!open) return null;

  const navButton = "grid size-9 place-items-center rounded-md text-[var(--color-muted-foreground)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] disabled:pointer-events-none disabled:opacity-40 sm:size-8";

  return (
    <aside
      ref={panelRef}
      role="dialog"
      aria-modal={modal}
      aria-labelledby={titleId}
      aria-busy={state === "loading" || undefined}
      tabIndex={-1}
      className={cn(
        "flex flex-col bg-[var(--color-popover)] text-[var(--color-popover-foreground)] outline-none",
        inline
          ? "relative h-[28rem] w-full max-w-[30rem] overflow-hidden rounded-xl border border-[var(--color-border)] shadow-[var(--shadow-md)]"
          : [
              "fixed inset-0 z-40",
              "md:inset-y-0 md:left-auto md:right-0 md:w-[30rem] md:max-w-full md:border-l md:border-[var(--color-border)] md:shadow-[var(--shadow-lg)]",
              "animate-in fade-in-0 duration-150 motion-reduce:animate-none",
            ],
        className,
      )}
    >
      <header className="flex shrink-0 items-center gap-2 border-b border-[var(--color-border)] px-4 py-3">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1">
          <h2 id={titleId} className="min-w-0 truncate text-sm font-semibold">
            {title}
          </h2>
          {status}
        </div>
        {(onPrevious || onNext) && (
          <div className="flex shrink-0 items-center">
            <button type="button" className={navButton} onClick={onPrevious} disabled={!onPrevious} aria-label={t("ui.data.panel.previous")}>
              <ChevronLeftIcon aria-hidden className="size-4" />
            </button>
            <button type="button" className={navButton} onClick={onNext} disabled={!onNext} aria-label={t("ui.data.panel.next")}>
              <ChevronRightIcon aria-hidden className="size-4" />
            </button>
          </div>
        )}
        <button type="button" className={navButton} onClick={onClose} aria-label={t("ui.data.panel.close")}>
          <XIcon aria-hidden className="size-4" />
        </button>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">
        {state === "loading" ? (
          <div role="status" className="space-y-3">
            <span className="sr-only">{t("ui.data.panel.loading")}</span>
            <Skeleton className="h-5 w-2/3" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-5/6" />
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-4 w-1/2" />
          </div>
        ) : state === "error" ? (
          (errorContent ?? (
            <p role="alert" className="text-sm text-[var(--color-destructive)]">
              {t("ui.data.panel.error")}
            </p>
          ))
        ) : state === "notFound" ? (
          (notFoundContent ?? (
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("ui.data.panel.notFound")}</p>
          ))
        ) : (
          children
        )}
      </div>

      {footer && state === "ready" && (
        <footer className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-[var(--color-border)] bg-[var(--color-popover)] px-4 py-3">
          {footer}
        </footer>
      )}
    </aside>
  );
}
