"use client";

/**
 * SidePanel: look at one row's detail without losing the list.
 *
 * A panel on the right edge, up to 480px wide, over the page. Non-modal: the
 * list behind it keeps working (no overlay, no focus trap), so a person can
 * click or arrow down the list and the panel follows. Below 768px it is a
 * full-screen sheet and the footer stays fixed at the bottom.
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
import { ARROW_WIDGETS, panelKeyAction, pickReturnTarget } from "./side-panel-logic";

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

  React.useEffect(() => {
    if (!open || inline) return;
    const opener = document.activeElement as HTMLElement | null;
    panelRef.current?.focus({ preventScroll: true });
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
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
      // Read the named element now, not at open: its row may have re-rendered.
      // eslint-disable-next-line react-hooks/exhaustive-deps
      pickReturnTarget(returnFocusRef?.current, opener, document.body)?.focus({ preventScroll: true });
    };
  }, [open, inline, returnFocusRef]);

  if (!open) return null;

  const navButton = "grid size-9 place-items-center rounded-md text-[var(--color-muted-foreground)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] disabled:pointer-events-none disabled:opacity-40 sm:size-8";

  return (
    <aside
      ref={panelRef}
      role="dialog"
      aria-modal="false"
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
