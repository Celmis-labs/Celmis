"use client";

import { useEffect, useRef, type KeyboardEvent, type RefObject } from "react";

import { MENU_ITEM_SELECTOR, menuKeyTarget, menuTakesEscape, openingFocus } from "./menu-keys";

/** The items of this menu, in order: not the items of a menu inside it (the
 *  account menu holds the language menu), and not a disabled one. */
function itemsOf(menu: HTMLElement): HTMLElement[] {
  return Array.from(menu.querySelectorAll<HTMLElement>(MENU_ITEM_SELECTOR)).filter(
    (el) => el.closest('[role="menu"]') === menu
      && !el.hasAttribute("disabled")
      && el.getAttribute("aria-disabled") !== "true",
  );
}

/**
 * The keyboard of a menu drawn by hand (see menu-keys.ts for which, and
 * why): focus moves to an item when the menu appears, Down, Up, Home and End
 * move between the items, and Escape or Tab closes it and puts focus back on
 * the button that opened it.
 *
 * `shown` is true while the menu is on the page: the workspace menu appears
 * one render after it is opened, once its position is measured. Spread the
 * returned handler on the menu as `onKeyDownCapture`: capturing, so Down on
 * the language button moves to the next item instead of opening the
 * language list (Enter and Space still open it), while the keys pressed
 * inside that list are left to it.
 *
 * Focus goes back from an effect, after the closed menu has rendered: the
 * account button is drawn inside a tooltip only while its menu is closed, so
 * it is a new element by then and the old one is gone.
 *
 * The menu needs `tabIndex={-1}`: with no item yet it takes focus itself.
 * `itemsKey` changes when its items do (the workspace list arriving after
 * the panel opened), so focus then moves from the menu to the item.
 */
export function useMenuKeyboard({
  shown, menuRef, triggerRef, close, itemsKey,
}: {
  shown: boolean;
  menuRef: RefObject<HTMLElement | null>;
  triggerRef: RefObject<HTMLElement | null>;
  close: () => void;
  itemsKey?: unknown;
}): (e: KeyboardEvent<HTMLElement>) => void {
  const giveBack = useRef(false);

  useEffect(() => {
    const menu = menuRef.current;
    if (!shown || !menu) return;
    // Already on one of its items: the list changed under the person's
    // focus, which stays where they put it.
    const active = document.activeElement;
    if (active && active !== menu && menu.contains(active)) return;
    openingFocus(itemsOf(menu), menu).focus();
  }, [shown, menuRef, itemsKey]);

  useEffect(() => {
    if (shown || !giveBack.current) return;
    giveBack.current = false;
    triggerRef.current?.focus();
  }, [shown, triggerRef]);

  // Escape is heard on the document, so it also closes the menu when focus
  // is somewhere else, and in the capture phase, before the phone drawer
  // both menus sit in hears it (lib/drawer-focus.ts, a bubbling listener
  // registered first, since the drawer opens first). Taken, the press is
  // marked done so the drawer leaves it: one Escape closes the menu, the
  // next the drawer. Heard while bubbling, the drawer closed instead and the
  // menu stayed on the page with focus nowhere. A press inside a menu of
  // this one's (the language list) is left to that menu.
  useEffect(() => {
    if (!shown) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      const target = e.target instanceof Element ? e.target : null;
      const targetMenu = target?.closest('[role="menu"]') ?? null;
      if (!menuTakesEscape(e.key, e.defaultPrevented, targetMenu, menuRef.current)) return;
      e.preventDefault();
      giveBack.current = true;
      close();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [shown, close, menuRef]);

  return (e) => {
    const menu = menuRef.current;
    const target = e.target instanceof HTMLElement ? e.target : null;
    if (!menu || !target || target.closest('[role="menu"]') !== menu) return;
    if (e.key === "Tab") {
      // The panel is at the end of the page, so the next Tab stop after it
      // is not the one after the button. Back to the button instead.
      e.preventDefault();
      giveBack.current = true;
      close();
      return;
    }
    const items = itemsOf(menu);
    const next = menuKeyTarget(e.key, items.indexOf(target), items.length);
    if (next === null) return;
    e.preventDefault();
    e.stopPropagation();
    items[next].focus();
  };
}
