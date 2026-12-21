/**
 * Keyboard and focus for the sidebar while it is a drawer (below md).
 *
 * Open, it is a modal panel over the page: focus moves into it, Tab and
 * Shift+Tab go round inside it, Escape closes it, and on close focus goes
 * back to what opened it (the menu button), not to <body>. Both shells use
 * the same drawer state (`useShellChrome`), so both get this.
 */

import { useEffect, useRef } from "react";

export const DRAWER_ID = "app-sidebar";

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), ' +
  'textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Where Tab goes from `current` (-1: focus is outside the panel) among
 *  `count` stops; `back` for Shift+Tab. Wraps at both ends. */
export function nextStop(current: number, count: number, back: boolean): number {
  if (count <= 0) return -1;
  if (current < 0) return back ? count - 1 : 0;
  return back ? (current - 1 + count) % count : (current + 1) % count;
}

/** Whether a Tab press must be steered: only at the edges of the panel, or
 *  when focus has left it. In between the browser's own order is right. */
export function mustSteer(current: number, count: number, back: boolean): boolean {
  if (count <= 0) return false;
  if (current < 0) return true;
  return back ? current === 0 : current === count - 1;
}

function stops(panel: HTMLElement): HTMLElement[] {
  return Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (el) => !el.closest("[inert]") && el.getClientRects().length > 0,
  );
}

export function useDrawerFocus(open: boolean, close: () => void): void {
  const closeRef = useRef(close);
  useEffect(() => {
    closeRef.current = close;
  }, [close]);

  useEffect(() => {
    if (!open) return;
    const panel = document.getElementById(DRAWER_ID);
    if (!panel) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;

    // After the drawer has stopped being `invisible`: an element in a
    // visibility:hidden box cannot take focus.
    const frame = requestAnimationFrame(() => {
      if (!panel.contains(document.activeElement)) stops(panel)[0]?.focus();
    });

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        // A menu or dialog opened from the drawer closes itself first.
        if (e.defaultPrevented) return;
        e.preventDefault();
        closeRef.current();
        return;
      }
      if (e.key !== "Tab") return;
      const list = stops(panel);
      const current = list.indexOf(document.activeElement as HTMLElement);
      if (!mustSteer(current, list.length, e.shiftKey)) return;
      e.preventDefault();
      list[nextStop(current, list.length, e.shiftKey)]?.focus();
    };
    document.addEventListener("keydown", onKey);

    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("keydown", onKey);
      const back = opener?.isConnected
        ? opener
        : document.querySelector<HTMLElement>(`[aria-controls="${DRAWER_ID}"]`);
      // Only when focus would otherwise be lost: a link in the drawer that
      // navigated has already moved focus to the new page's content.
      if (!document.activeElement || document.activeElement === document.body || panel.contains(document.activeElement)) {
        back?.focus();
      }
    };
  }, [open]);
}
