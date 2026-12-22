"use client";

import { useEffect, useSyncExternalStore, type RefObject } from "react";

/**
 * Where the toasts go, so they never sit on something the person needs.
 *
 * Top-right by default: the agent launcher and its chat panel are at the
 * bottom-right (the whole bottom of a phone), and the agent's own errors and
 * "started" messages are toasts, so a toast at the bottom would cover the
 * composer it is about.
 *
 * While a SidePanel is open the top-right is its header (title, previous /
 * next, close): the right-hand column from 768px, the top of the full-screen
 * sheet below it. Toasts then open at the bottom-left, just above the panel's
 * footer as it is measured, so a footer that wraps to two rows of buttons is
 * still clear. The agent launcher and panel are under the SidePanel then
 * (z-25 under z-40), so nothing at the bottom-right needs keeping clear.
 */

/** Space between a toast and the panel footer under it, in px. */
export const TOAST_GAP = 16;

type Offset = { bottom: string };
export type ToastPlacement =
  | { position: "top-right"; offset?: undefined; mobileOffset?: undefined }
  | { position: "bottom-left"; offset: Offset; mobileOffset: Offset };

/** `footer`: the open panel's footer height in px (0 when it has none), or
 *  null when no panel is open. */
export function toastPlacement(footer: number | null): ToastPlacement {
  if (footer === null) return { position: "top-right" };
  const bottom = { bottom: `${Math.ceil(footer) + TOAST_GAP}px` };
  return { position: "bottom-left", offset: bottom, mobileOffset: bottom };
}

const footers = new Map<symbol, number>();
const listeners = new Set<() => void>();

/** A SidePanel says it is open, with its footer this tall (0: no footer), or
 *  with null that it has closed. */
export function reportOpenPanel(id: symbol, footer: number | null): void {
  const before = openPanelFooter();
  if (footer === null) footers.delete(id);
  else footers.set(id, footer);
  if (openPanelFooter() !== before) for (const l of listeners) l();
}

/** The tallest open panel footer, or null when no panel is open. */
export function openPanelFooter(): number | null {
  if (footers.size === 0) return null;
  return Math.max(...footers.values());
}

function subscribe(notify: () => void): () => void {
  listeners.add(notify);
  return () => listeners.delete(notify);
}

export function useToastPlacement(): ToastPlacement {
  const footer = useSyncExternalStore(subscribe, openPanelFooter, () => null);
  return toastPlacement(footer);
}

/** For SidePanel: report it open while `open`, with the height of the footer
 *  `footer` points at (followed as it wraps or unwraps), or none. */
export function useReportOpenPanel(open: boolean, footer: RefObject<HTMLElement | null> | null): void {
  const hasFooter = footer !== null;
  useEffect(() => {
    if (!open) return;
    const id = Symbol("side-panel");
    const el = footer?.current ?? null;
    const measure = () => reportOpenPanel(id, el ? el.getBoundingClientRect().height : 0);
    measure();
    const watch = el && typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    if (el) watch?.observe(el);
    return () => {
      watch?.disconnect();
      reportOpenPanel(id, null);
    };
    // `footer` is a ref: what changes is whether there is one.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, hasFooter]);
}
