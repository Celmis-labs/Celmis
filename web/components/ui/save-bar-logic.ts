/**
 * The pure parts of the save bar: how many things changed, which key press
 * is "save", and which link click should be held back to ask first. No DOM,
 * so each can be tested on its own.
 */

/** Anything the shortcut check needs from a KeyboardEvent. */
export type KeyLike = {
  key: string;
  metaKey: boolean;
  ctrlKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
};

function same(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const ka = Object.keys(a);
  const kb = Object.keys(b);
  if (ka.length !== kb.length) return false;
  return ka.every((k) => k in b && same((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k]));
}

/** How many top-level fields of `current` differ from `initial`. A field
 *  present on only one side counts as changed; objects and arrays are
 *  compared by content, so re-typing the saved value is not a change. */
export function countChanges(
  initial: Record<string, unknown>,
  current: Record<string, unknown>,
): number {
  const keys = new Set([...Object.keys(initial), ...Object.keys(current)]);
  let n = 0;
  for (const k of keys) if (!same(initial[k], current[k])) n += 1;
  return n;
}

/** Cmd+S on a Mac, Ctrl+S elsewhere; Alt or Shift in the chord make it some
 *  other command. */
export function isSaveShortcut(e: KeyLike): boolean {
  return e.key.toLowerCase() === "s" && (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey;
}

/** Whether the shortcut should save now: only with something to save and not
 *  while a save is already running. */
export function shortcutSaves(e: KeyLike, state: { dirty: number; saving: boolean }): boolean {
  return state.dirty > 0 && !state.saving && isSaveShortcut(e);
}

/** What the hint beside Save says. */
export function shortcutLabel(platform: "mac" | "other"): string {
  return platform === "mac" ? "⌘S" : "Ctrl+S";
}

export function isApplePlatform(platform: string | undefined): boolean {
  return /mac|iphone|ipad|ipod/i.test(platform ?? "");
}

/** The plural categories the translated strings are looked up by, most
 *  specific first. `other` is always the last candidate, so a language
 *  without its own wording for `few` falls back to the general one. */
export function pluralKeys(base: string, count: number, locale: string): string[] {
  let category = "other";
  try {
    category = new Intl.PluralRules(locale).select(count);
  } catch {
    /* unknown locale tag: use the general wording */
  }
  return category === "other" ? [`${base}.other`] : [`${base}.${category}`, `${base}.other`];
}

export type ClickLike = {
  defaultPrevented: boolean;
  button: number;
  metaKey: boolean;
  ctrlKey: boolean;
  shiftKey: boolean;
  altKey: boolean;
};

export type AnchorLike = {
  href: string;
  target: string;
  hasDownload: boolean;
};

/**
 * Is this click a same-site navigation the browser would not warn about?
 * Those are the ones the save bar holds back and asks about. New-tab clicks
 * (modifier keys, target=_blank), downloads, other origins (the browser's own
 * `beforeunload` prompt covers those) and links to the page itself are left
 * alone. Returns the destination as a path, or null.
 */
export function interceptedDestination(
  click: ClickLike,
  anchor: AnchorLike,
  location: { origin: string; href: string },
): string | null {
  if (click.defaultPrevented || click.button !== 0) return null;
  if (click.metaKey || click.ctrlKey || click.shiftKey || click.altKey) return null;
  if (anchor.hasDownload) return null;
  if (anchor.target && anchor.target !== "_self") return null;
  let url: URL;
  try {
    url = new URL(anchor.href, location.href);
  } catch {
    return null;
  }
  if (url.origin !== location.origin) return null;
  const here = new URL(location.href);
  // A hash on this very page is not leaving it.
  if (url.pathname === here.pathname && url.search === here.search) return null;
  return `${url.pathname}${url.search}${url.hash}`;
}

/** How much room the page keeps clear at the bottom while a sticky save bar
 *  is shown, as `scroll-padding-bottom` on the document: the bar's height,
 *  the gap it floats above the edge (its `bottom`), and a little air, so a
 *  field the browser scrolls to on focus stops above the bar, not under it
 *  (WCAG 2.4.11). Whole pixels, never negative. */
export function saveBarScrollPadding(barHeight: number, bottomOffset: number, gap = 8): number {
  const sum = [barHeight, bottomOffset, gap].map((n) => (Number.isFinite(n) && n > 0 ? n : 0));
  return Math.ceil(sum[0] + sum[1] + sum[2]);
}

export type RectLike = { top: number; bottom: number };

/**
 * How far to scroll the page down so that a focused element the sticky bar
 * covers ends up above it: 0 when it is not covered. Never more than the
 * element's distance from the top of the viewport, so an element taller than
 * the room above the bar keeps its top on screen rather than sliding off it.
 * Browsers that honour `scroll-padding` for focus already do this; this is
 * the fallback for those that do not, and for focus that does not scroll.
 */
export function obscuredScrollDelta(target: RectLike, bar: RectLike, gap = 8): number {
  const overlaps = target.bottom > bar.top && target.top < bar.bottom;
  if (!overlaps) return 0;
  return Math.max(0, Math.min(target.bottom - bar.top + gap, target.top));
}
