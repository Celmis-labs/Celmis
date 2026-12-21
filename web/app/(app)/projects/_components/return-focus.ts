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
