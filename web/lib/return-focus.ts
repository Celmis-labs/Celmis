"use client";

import { useCallback, useLayoutEffect, useRef } from "react";

/**
 * A dialog opened from state (not through a Radix trigger) has no trigger for
 * Radix to give focus back to, so focus fell to the page body on close. Pick
 * the element to refocus: the one told explicitly (a menu's trigger, since the
 * menu item that was focused is gone), else the one focused when it opened.
 * Pure so it can be tested without a DOM.
 */
export function pickReturnTarget<T extends { isConnected: boolean }>(
  remembered: T | null,
  active: T | null,
  body: T | null,
  fallback: T | null = null,
): T | null {
  for (const el of [remembered, active, fallback]) {
    if (el && el !== body && el.isConnected) return el;
  }
  return null;
}

/**
 * Give focus back to whatever opened a state-driven dialog. Pass the result's
 * `onCloseAutoFocus` to the dialog content. `remember(el)` names the element
 * when the one focused at opening is not it (a menu item that closes with the menu).
 */
export function useReturnFocus(open: boolean, fallback?: () => HTMLElement | null) {
  const opener = useRef<HTMLElement | null>(null);
  const explicit = useRef<HTMLElement | null>(null);

  // A layout effect runs before Radix moves focus into the dialog.
  useLayoutEffect(() => {
    if (open && !explicit.current) {
      const el = document.activeElement;
      opener.current = el instanceof HTMLElement && el !== document.body ? el : null;
    }
  }, [open]);

  const remember = useCallback((el: HTMLElement | null | undefined) => {
    explicit.current = el ?? null;
  }, []);

  const onCloseAutoFocus = useCallback((event: Event) => {
    // The opener can be gone by now: saving the first channel swaps the empty
    // state, and its button, for the list. `fallback` names where to go then.
    const target = pickReturnTarget(explicit.current, opener.current, document.body, fallback?.() ?? null);
    explicit.current = null;
    opener.current = null;
    if (!target) return;
    event.preventDefault();
    target.focus();
  }, [fallback]);

  return { remember, onCloseAutoFocus };
}
