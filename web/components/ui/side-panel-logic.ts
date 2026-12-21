/** The pure half of SidePanel: what a key does while the panel is open. */

import { isTypingTarget, type KeyLike, type TargetLike } from "./data-table-logic";

export type PanelKeyAction = "close" | "previous" | "next";

export type PanelKeyEvent = KeyLike & {
  defaultPrevented?: boolean;
  target?: TargetLike;
  /** The key landed inside a widget that owns the arrow keys (a tab list, a
   *  radio group, a slider, an open menu). */
  inArrowWidget?: boolean;
};

/**
 * Esc closes. Left and Right (the arrows) go to the previous and next row's
 * panel, but never while typing, never with a modifier, never when a widget
 * inside the panel has already used the key, and never inside a widget that
 * owns the arrows. A key somebody else handled (`defaultPrevented`: a menu
 * closing on Esc) is not the panel's.
 */
export function panelKeyAction(e: PanelKeyEvent): PanelKeyAction | null {
  if (e.defaultPrevented) return null;
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  if (e.key === "Escape") return "close";
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return null;
  if (e.shiftKey || isTypingTarget(e.target) || e.inArrowWidget) return null;
  return e.key === "ArrowLeft" ? "previous" : "next";
}

/** Selector of the widgets that keep the arrow keys for themselves. */
export const ARROW_WIDGETS =
  '[role="tablist"],[role="radiogroup"],[role="slider"],[role="menu"],[role="listbox"],[role="combobox"],[role="tree"],[role="grid"]';

/** Where focus goes when the panel closes: the element the page named, if it
 *  is still on the page; else the one that was focused when the panel opened;
 *  else nowhere (never `body`, which would reset the next Tab to the top). */
export function pickReturnTarget<T extends { isConnected: boolean }>(
  named: T | null | undefined,
  opener: T | null | undefined,
  body?: unknown,
): T | null {
  for (const el of [named, opener]) if (el && el.isConnected && el !== body) return el;
  return null;
}
