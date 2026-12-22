// Small keyboard and focus helpers for the Models and providers tabs.

/** Room kept above a sticky bar, so a focused field is never under it. */
const BAR_GAP = 16;

/**
 * The `scroll-padding-bottom` the page needs while sticky Save bars are on
 * screen: the tallest of them plus a gap, or "" (none) when there is none.
 * A bar inside a hidden tab measures 0 and does not count.
 */
export function scrollPaddingFor(heights: Iterable<number>, gap = BAR_GAP): string {
  let max = 0;
  for (const h of heights) if (h > max) max = h;
  return max > 0 ? `${Math.ceil(max + gap)}px` : "";
}

const barHeights = new Map<symbol, number>();

/** Records the height of one sticky bar (`null` when it goes) and keeps the
 *  document's scroll padding in step, so the browser scrolls a field that
 *  takes focus to above the bar rather than under it (WCAG 2.4.11). */
export function setStickyBarHeight(key: symbol, height: number | null): void {
  if (height === null) barHeights.delete(key);
  else barHeights.set(key, height);
  if (typeof document === "undefined") return;
  document.documentElement.style.scrollPaddingBottom = scrollPaddingFor(barHeights.values());
}

/** The parts of a key press `/` is judged on. */
export type SlashPress = {
  key: string;
  metaKey: boolean;
  ctrlKey: boolean;
  altKey: boolean;
  defaultPrevented?: boolean;
};

/**
 * Whether a key press is the page's "focus the search" `/`: a bare slash,
 * not typed into a field (where it is a character), not already handled.
 */
export function isSlashShortcut(e: SlashPress, target: { tag: string; editable: boolean } | null): boolean {
  if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented) return false;
  if (!target) return true;
  if (target.editable) return false;
  return !["INPUT", "TEXTAREA", "SELECT"].includes(target.tag.toUpperCase());
}
