/**
 * The keyboard rule of a tab list, kept free of React so it can be tested in
 * plain node (the WAI-ARIA Tabs pattern, horizontal, automatic activation):
 * Left and Right move to the neighbour and wrap, Home and End jump to the
 * ends. Everything else is not the tab list's key.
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

/** The DOM id of a tab or of its panel. `aria-controls` and `aria-labelledby`
 *  are space-separated id lists, so a value with a space in it must not reach
 *  them as it is. */
export function tabDomId(base: string, part: "tab" | "panel", value: string): string {
  return `${base}-${part}-${value.replace(/[^\w-]/g, (c) => `_${c.charCodeAt(0).toString(16)}`)}`;
}
