/**
 * Where the section tab strip has to scroll to show its current tab.
 *
 * Pure, so it can be tested without a browser: the strip passes its own box,
 * the tab's box (both from getBoundingClientRect), its scrollLeft and how far
 * it can scroll. Returns the new scrollLeft, or null when the tab is already
 * fully in view (then the strip stays where the person left it).
 */

/** Room left beside the tab, so it does not sit flush against the edge and
 *  the next tab peeks in as a hint that the row scrolls. */
export const REVEAL_MARGIN = 16;

type Box = { left: number; right: number };

export function scrollLeftToReveal(
  strip: Box,
  tab: Box,
  scrollLeft: number,
  maxScrollLeft: number,
  margin: number = REVEAL_MARGIN,
): number | null {
  let next: number;
  if (tab.left < strip.left) next = scrollLeft - (strip.left - tab.left) - margin;
  else if (tab.right > strip.right) {
    // A tab wider than the strip: show its start, which holds the words.
    const overflow = tab.right - strip.right + margin;
    const toStart = tab.left - strip.left;
    next = scrollLeft + Math.min(overflow, toStart);
  } else return null;
  return Math.max(0, Math.min(Math.max(0, maxScrollLeft), Math.round(next)));
}
