"use client";

import { useEffect, useRef, type KeyboardEvent, type RefObject } from "react";

import { initialMenuItem, MENU_ITEM_SELECTOR, menuKeyTarget } from "./menu-keys";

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
 */
export function useMenuKeyboard({
  shown, menuRef, triggerRef, close,
}: {
  shown: boolean;
  menuRef: RefObject<HTMLElement | null>;
  triggerRef: RefObject<HTMLElement | null>;
  close: () => void;
}): (e: KeyboardEvent<HTMLElement>) => void {
  const giveBack = useRef(false);

  useEffect(() => {
    const menu = menuRef.current;
    if (!shown || !menu) return;
    initialMenuItem(itemsOf(menu))?.focus();
  }, [shown, menuRef]);

  useEffect(() => {
    if (shown || !giveBack.current) return;
    giveBack.current = false;
    triggerRef.current?.focus();
  }, [shown, triggerRef]);

  // Escape is heard on the document, so it also closes the menu when focus
  // is somewhere else. A menu inside this one that handles Escape itself
  // stops the event before it gets here (see language-switcher.tsx).
  useEffect(() => {
    if (!shown) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      giveBack.current = true;
      close();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [shown, close]);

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
