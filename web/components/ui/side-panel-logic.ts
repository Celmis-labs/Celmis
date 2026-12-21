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

/** What `inertTargets` needs of an element: its children, and whether it
 *  holds another one. */
export type TreeLike<T> = { children: ArrayLike<T>; contains(other: T): boolean; tagName?: string };

const NEVER_INERT = new Set(["SCRIPT", "STYLE", "TEMPLATE", "LINK", "META", "NOSCRIPT"]);

/**
 * On a phone the panel is a full-screen sheet, so it is modal there: the page
 * under it must not take focus or clicks. These are the elements to mark
 * `inert` for that: every sibling of each element in `keep` and of each of
 * its ancestors up to `root`. Anything that holds a kept element (the page
 * wrapper the panel sits in, the toaster's region) is walked into rather than
 * made inert, so the panel and the toasts stay live.
 */
export function inertTargets<T extends TreeLike<T>>(root: T, keep: readonly T[]): T[] {
  const out: T[] = [];
  const walk = (parent: T) => {
    for (const child of Array.from(parent.children)) {
      if (keep.includes(child)) continue;
      if (keep.some((k) => child.contains(k))) walk(child);
      else if (!NEVER_INERT.has((child.tagName ?? "").toUpperCase())) out.push(child);
    }
  };
  walk(root);
  return out;
}

/**
 * Tab while the panel is modal: from the last control back to the first,
 * Shift+Tab from the first (or from the panel itself) to the last. Null
 * leaves the move to the browser, which stays inside the panel.
 */
export function trapTabTarget<T>(controls: readonly T[], active: T | null, shift: boolean, panel: T): T | null {
  if (controls.length === 0) return panel;
  const first = controls[0];
  const last = controls[controls.length - 1];
  const inside = active !== null && controls.includes(active);
  if (shift) return !inside || active === first ? last : null;
  if (active === last) return first;
  return inside || active === panel ? null : first;
}
