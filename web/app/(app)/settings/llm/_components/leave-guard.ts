"use client";

import { useEffect, useRef } from "react";

/** The parts of a click on a link that decide whether leaving needs asking. */
export type LinkClick = {
  href: string | null;
  target: string | null;
  download: boolean;
  button: number;
  modified: boolean;
};

/**
 * The page a click on a link would leave for, when that click must first ask
 * about unsaved changes; `null` when it need not: nothing unsaved, a click the
 * browser handles in another tab or window (a modifier, middle button,
 * target, download), a link to another site, or a link that stays on this
 * page (same path and query: a hash, or a tab of this page).
 */
export function guardedDestination(click: LinkClick, dirty: boolean, here: URL): string | null {
  if (!dirty || !click.href) return null;
  if (click.button !== 0 || click.modified || click.download) return null;
  if (click.target && click.target !== "_self") return null;
  let to: URL;
  try { to = new URL(click.href, here); } catch { return null; }
  if (to.origin !== here.origin) return null;
  if (to.pathname === here.pathname) return null;
  return to.pathname + to.search + to.hash;
}

/**
 * Asks before an in-app link leaves the page while something is unsaved. A
 * reload or a closed tab is the browser's beforeunload; this is the other half:
 * Next.js links navigate without unloading, so they lost drafts silently. The
 * listener runs in the capture phase on the document, ahead of the link's own
 * handler, and only stops the click when there is something to lose.
 */
export function useLeaveGuard(dirty: boolean, ask: () => Promise<boolean>, go: (to: string) => void) {
  const state = useRef({ dirty, ask, go });
  useEffect(() => { state.current = { dirty, ask, go }; });
  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      const a = (e.target as Element | null)?.closest?.("a[href]");
      if (!(a instanceof HTMLAnchorElement)) return;
      const to = guardedDestination({
        href: a.getAttribute("href"),
        target: a.getAttribute("target"),
        download: a.hasAttribute("download"),
        button: e.button,
        modified: e.metaKey || e.ctrlKey || e.shiftKey || e.altKey,
      }, state.current.dirty, new URL(window.location.href));
      if (!to) return;
      e.preventDefault();
      e.stopPropagation();
      void state.current.ask().then((leave) => { if (leave) state.current.go(to); });
    };
    document.addEventListener("click", onClick, true);
    return () => document.removeEventListener("click", onClick, true);
  }, []);
}
