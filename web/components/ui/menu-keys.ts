/**
 * The rules of a menu opened from a button (the WAI-ARIA Menu Button
 * pattern), kept free of React and the DOM so they run in plain node: which
 * item takes focus when the menu opens, and where Up, Down, Home and End move
 * it. Down and Up wrap at the ends.
 *
 * For the two menus in the shell that cannot be the Radix `DropdownMenu`
 * (components/ui/dropdown-menu.tsx), which every other menu is: the
 * workspace switcher, whose panel is a portal measured by hand for reasons
 * pinned in tests/web/test_first_run_affordances.py, and the account menu,
 * which holds the language menu (itself a Radix menu) and the theme button.
 * `use-menu-keyboard.ts` applies these rules to them.
 */

/** What counts as an item: a menu item of any kind, or a plain button or
 *  link placed in the menu (the account menu's language and theme buttons). */
export const MENU_ITEM_SELECTOR = [
  '[role="menuitem"]', '[role="menuitemradio"]', '[role="menuitemcheckbox"]',
  "button", "a[href]",
].join(", ");

/** The index a key moves focus to in a menu of `count` items, or null when
 *  the key is not one the menu moves on. `current` is the focused item; -1
 *  (focus is not on an item) enters from the matching end. */
export function menuKeyTarget(key: string, current: number, count: number): number | null {
  if (count <= 0) return null;
  const inside = current >= 0 && current < count;
  switch (key) {
    case "ArrowDown":
      return inside ? (current + 1) % count : 0;
    case "ArrowUp":
      return inside ? (current - 1 + count) % count : count - 1;
    case "Home":
      return 0;
    case "End":
      return count - 1;
    default:
      return null;
  }
}

/** The part of an element the opening focus reads; a real HTMLElement fits. */
export type MenuItemLike = { getAttribute: (name: string) => string | null };

/** The item that takes focus when the menu opens: the chosen one of a set of
 *  choices (the active workspace), else the first. */
export function initialMenuItem<T extends MenuItemLike>(items: readonly T[]): T | null {
  return items.find((item) => item.getAttribute("aria-checked") === "true") ?? items[0] ?? null;
}

/**
 * Whether an Escape press is this menu's to close. `targetMenu` is the
 * nearest menu around where the key was pressed (null when focus is outside
 * every menu: on the page, in the phone drawer, on the button), `menu` this
 * one. A press inside another menu (the language list opened from the
 * account menu) belongs to that menu; one already taken by something above
 * (`defaultPrevented`) belongs to it. Everything else is this menu's, even
 * with focus in the drawer the menu was opened from: the menu is drawn over
 * the drawer, so it closes first and the drawer stays.
 */
export function menuTakesEscape<M>(
  key: string, defaultPrevented: boolean, targetMenu: M | null, menu: M,
): boolean {
  if (key !== "Escape" || defaultPrevented) return false;
  return targetMenu === null || targetMenu === menu;
}

/** What takes focus when the menu appears: its opening item, or the menu
 *  itself when it has none yet (the workspace list has not arrived, or is
 *  empty), so the keys still reach it instead of staying on the button. */
export function openingFocus<T extends MenuItemLike, M>(items: readonly T[], menu: M): T | M {
  return initialMenuItem(items) ?? menu;
}
