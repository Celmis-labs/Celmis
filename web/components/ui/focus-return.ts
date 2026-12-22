/** The part of an element this decision reads; a real HTMLElement fits. */
export type FocusCandidate = {
  isConnected: boolean;
  tagName?: string;
  disabled?: boolean;
  hidden?: boolean;
  getAttribute?: (name: string) => string | null;
  focus: () => void;
};

/**
 * Where focus goes when a dialog or sheet closes. Radix only restores focus
 * to a `DialogTrigger`; a dialog opened from state has none, and focus falls
 * to <body>. The element that had focus when the dialog mounted is the
 * opener, so it is the answer, as long as it can still take focus: it was
 * not removed (a deleted row), is not disabled or hidden, and is not the
 * page itself. `null` means leave Radix's default.
 */
export function focusReturnTarget<T extends FocusCandidate>(opener: T | null | undefined): T | null {
  if (!opener || !opener.isConnected) return null;
  const tag = opener.tagName?.toLowerCase();
  if (tag === "body" || tag === "html") return null;
  if (opener.disabled || opener.hidden) return null;
  if (opener.getAttribute?.("aria-disabled") === "true") return null;
  if (opener.getAttribute?.("aria-hidden") === "true") return null;
  return opener;
}

/**
 * The opener to remember when a dialog mounts. A dialog opened from a menu
 * item mounts while that item has focus, and the item is gone as soon as the
 * menu closes, so focus would fall to <body>. Radix labels a menu by its
 * trigger (`aria-labelledby`), so an item inside a menu stands for the button
 * that opened the menu; for a submenu, the walk goes on up to the top menu.
 * `menuOf` gives the id a focused element's enclosing menu is labelled by
 * (or null outside a menu); `byId` finds an element by id.
 */
export function resolveOpener<T>(
  active: T | null,
  menuOf: (el: T) => string | null,
  byId: (id: string) => T | null,
): T | null {
  let current = active;
  for (let depth = 0; current && depth < 4; depth++) {
    const id = menuOf(current);
    if (!id) return current;
    const trigger = byId(id);
    if (!trigger || trigger === current) return current;
    current = trigger;
  }
  return current;
}
