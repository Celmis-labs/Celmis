/**
 * A row of tabs wider than its box scrolls sideways. On a phone the current
 * tab can then sit past the right edge, cut to "Mem", until somebody swipes.
 * These keep it in view by moving the row's own scroll, never the page's
 * (scrollIntoView would scroll the page as well).
 */

/** The scrollLeft that shows an item of `itemWidth` at `itemLeft` (both in
 *  the row's scroll coordinates) in a box `width` wide now at `scrollLeft`.
 *  An item already in view leaves the scroll where it is; one wider than the
 *  box shows its start. */
export function scrollLeftToShow(
  scrollLeft: number,
  width: number,
  itemLeft: number,
  itemWidth: number,
): number {
  if (itemLeft < scrollLeft) return Math.max(0, itemLeft);
  const right = itemLeft + itemWidth;
  if (right > scrollLeft + width) return Math.max(0, Math.min(itemLeft, right - width));
  return scrollLeft;
}

/** Scroll `row` so its child matching `selector` (the current tab) is in
 *  view. Measured with bounding boxes, so it does not depend on which
 *  ancestor is the offset parent. */
export function keepCurrentInView(row: HTMLElement | null, selector = '[aria-current="page"]'): void {
  if (!row || row.scrollWidth <= row.clientWidth) return;
  const item = row.querySelector<HTMLElement>(selector);
  if (!item) return;
  const box = row.getBoundingClientRect();
  const at = item.getBoundingClientRect();
  const left = at.left - box.left + row.scrollLeft;
  const next = scrollLeftToShow(row.scrollLeft, row.clientWidth, left, at.width);
  if (next !== row.scrollLeft) row.scrollLeft = next;
}
