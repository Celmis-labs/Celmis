/**
 * The rules of a tab list, kept free of React so they can be tested in plain
 * node (the WAI-ARIA Tabs pattern, horizontal, automatic activation): the
 * keys (Left and Right move to the neighbour and wrap, Home and End jump to
 * the ends; everything else is not the tab list's key), which tab is the stop
 * in the Tab order, and when a tab may name its panel.
 */

/** The index a key moves to in a list of `count` tabs, or null when the key
 *  is not handled. `current` is the focused tab; -1 (focus is not on a tab)
 *  enters the list from the matching end. */
export function tabKeyTarget(key: string, current: number, count: number): number | null {
  if (count <= 0) return null;
  const inside = current >= 0 && current < count;
  switch (key) {
    case "ArrowRight":
      return inside ? (current + 1) % count : 0;
    case "ArrowLeft":
      return inside ? (current - 1 + count) % count : count - 1;
    case "Home":
      return 0;
    case "End":
      return count - 1;
    default:
      return null;
  }
}

/** The value of the one tab in the page's Tab order (roving tabindex): the
 *  selected one, or the first when the value matches none of `values`, or the
 *  list could not be reached by keyboard at all. `values` are the tabs in
 *  document order; empty while they are not known yet (the server render),
 *  when the selected value is the best guess. */
export function tabStop(values: readonly string[], selected: string): string {
  if (values.length === 0 || values.includes(selected)) return selected;
  return values[0];
}

/** How many mounted panels carry each value, after one mounts (+1) or
 *  unmounts (-1). A new map: the old one is React state. */
export function countPanel(
  counts: ReadonlyMap<string, number>, value: string, delta: 1 | -1,
): ReadonlyMap<string, number> {
  const next = new Map(counts);
  const n = (next.get(value) ?? 0) + delta;
  if (n > 0) next.set(value, n);
  else next.delete(value);
  return next;
}

/** The tab's `aria-controls`: its panel's id, whenever a panel for it is
 *  mounted, selected or not (a panel that is not shown is in the document,
 *  hidden). A tab row used as a plain switch, with no panels, points at
 *  nothing; a reference to an id that is not in the document is an error,
 *  not a hint. */
export function tabControls(
  base: string, value: string, panels: ReadonlyMap<string, number>,
): string | undefined {
  if (!panels.has(value)) return undefined;
  return tabDomId(base, "panel", value);
}

/** The DOM id of a tab or of its panel. `aria-controls` and `aria-labelledby`
 *  are space-separated id lists, so a value with a space in it must not reach
 *  them as it is. */
export function tabDomId(base: string, part: "tab" | "panel", value: string): string {
  return `${base}-${part}-${value.replace(/[^\w-]/g, (c) => `_${c.charCodeAt(0).toString(16)}`)}`;
}
