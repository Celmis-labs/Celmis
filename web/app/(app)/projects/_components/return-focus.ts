import { useCallback, useRef } from "react";

/** The element focus should go back to, or null when it is gone. */
export function focusTarget(el: { isConnected: boolean; focus: () => void } | null): typeof el {
  return el && el.isConnected ? el : null;
}

/**
 * A dialog opened from state, not from a DialogTrigger, has nothing for Radix
 * to return focus to, so focus falls to the page. `remember` takes the opener
 * when the dialog opens; spread `onCloseAutoFocus` on the DialogContent.
 */
export function useReturnFocus() {
  const opener = useRef<HTMLElement | null>(null);
  const remember = useCallback((el: HTMLElement | null) => {
    opener.current = el;
  }, []);
  const onCloseAutoFocus = useCallback((e: Event) => {
    const el = focusTarget(opener.current);
    opener.current = null;
    if (!el) return;
    e.preventDefault();
    el.focus();
  }, []);
  return { remember, onCloseAutoFocus };
}

type Opener = { isConnected: boolean; focus: () => void };
type Probe = {
  closest?: (sel: string) => { getAttribute: (n: string) => string | null } | null;
} & Opener;

/**
 * The element a confirm dialog should hand focus back to. A menu item that
 * opened it unmounts with the menu, so the menu's own trigger (named by the
 * menu's aria-labelledby) is used instead.
 */
export function confirmOpener(
  active: Probe | null,
  byId: (id: string) => Opener | null,
): Opener | null {
  if (!active) return null;
  const menu = active.closest?.('[role="menu"]');
  const triggerId = menu?.getAttribute("aria-labelledby");
  if (triggerId) {
    const trigger = byId(triggerId);
    if (trigger) return trigger;
  }
  return active;
}

/**
 * Wraps useConfirm's `confirm` so focus returns to the opener once the dialog
 * closes. The shared dialog has no trigger to return to.
 */
export function withReturnFocus<O, R>(confirm: (o: O) => Promise<R>): (o: O) => Promise<R> {
  return async (o) => {
    const opener = confirmOpener(
      document.activeElement as unknown as Probe | null,
      (id) => document.getElementById(id) as unknown as Opener | null,
    );
    const result = await confirm(o);
    window.setTimeout(() => focusTarget(opener)?.focus(), 0);
    return result;
  };
}
