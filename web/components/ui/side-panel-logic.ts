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

/** What `tabStops` needs to know of one element of the panel, in document
 *  order. */
export type StopCandidate<T> = {
  node: T;
  /** A control (a link, an enabled button or field, a `tabindex`), visible
   *  and not inert. */
  control: boolean;
  /** Its `tabIndex`: -1 for the roving items of a tab list, radio group or
   *  toggle group that are not the current one, which Tab skips. */
  tabIndex: number;
  /** A box that scrolls (overflow auto or scroll, with more to show) and has
   *  no `tabindex` of its own. Chrome puts one in the Tab order when nothing
   *  inside it can take focus. */
  scroller: boolean;
};

/**
 * The panel's Tab stops, in order: its controls that Tab reaches, and each
 * scrolling box with no such control inside it. Only used to find where a
 * wrap lands, and the panel moves focus there only if the browser accepts it,
 * so a scroller Safari skips is passed over rather than trapping focus.
 */
export function tabStops<T>(nodes: readonly StopCandidate<T>[], contains: (outer: T, inner: T) => boolean): T[] {
  const controls = nodes.filter((n) => n.control && n.tabIndex >= 0).map((n) => n.node);
  return nodes
    .filter((n) => (n.control ? n.tabIndex >= 0 : n.scroller && !controls.some((c) => contains(n.node, c))))
    .map((n) => n.node);
}

/** Does a scrolling box hold more than it shows? */
export function scrollsMore(box: {
  overflowX: string;
  overflowY: string;
  scrollWidth: number;
  clientWidth: number;
  scrollHeight: number;
  clientHeight: number;
}): boolean {
  const scrolls = (v: string) => v === "auto" || v === "scroll";
  return (
    (scrolls(box.overflowY) && box.scrollHeight > box.clientHeight) ||
    (scrolls(box.overflowX) && box.scrollWidth > box.clientWidth)
  );
}

/**
 * Shift+Tab while the panel is modal: from its first stop, or from the panel
 * itself, it goes round to the last stop instead of leaving the page. Every
 * other Shift+Tab, and every Tab, is the browser's; a Tab past the last stop
 * lands on the panel's end marker, which sends focus to the first.
 */
export function shiftTabWraps<T>(stops: readonly T[], active: T | null, panel: T): boolean {
  return active === panel || stops.length === 0 || active === stops[0];
}
