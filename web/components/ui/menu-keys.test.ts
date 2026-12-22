import { describe, expect, it } from "vitest";

import { initialMenuItem, MENU_ITEM_SELECTOR, menuKeyTarget, menuTakesEscape, openingFocus } from "./menu-keys";

describe("menuKeyTarget", () => {
  it("moves down and up one item, wrapping at the ends", () => {
    expect(menuKeyTarget("ArrowDown", 0, 3)).toBe(1);
    expect(menuKeyTarget("ArrowDown", 2, 3)).toBe(0);
    expect(menuKeyTarget("ArrowUp", 1, 3)).toBe(0);
    expect(menuKeyTarget("ArrowUp", 0, 3)).toBe(2);
  });

  it("jumps to the ends with Home and End", () => {
    expect(menuKeyTarget("Home", 2, 4)).toBe(0);
    expect(menuKeyTarget("End", 0, 4)).toBe(3);
  });

  it("enters from the matching end when focus is not on an item", () => {
    expect(menuKeyTarget("ArrowDown", -1, 3)).toBe(0);
    expect(menuKeyTarget("ArrowUp", -1, 3)).toBe(2);
  });

  it("leaves every other key, and an empty menu, alone", () => {
    for (const key of ["Enter", " ", "Tab", "Escape", "ArrowLeft", "ArrowRight", "a"]) {
      expect(menuKeyTarget(key, 0, 3), key).toBeNull();
    }
    expect(menuKeyTarget("ArrowDown", -1, 0)).toBeNull();
  });
});

describe("initialMenuItem", () => {
  const item = (checked?: boolean) => ({
    getAttribute: (name: string) => (name === "aria-checked" && checked !== undefined ? String(checked) : null),
  });

  it("focuses the chosen workspace, not the first row", () => {
    const rows = [item(false), item(true), item(false)];
    expect(initialMenuItem(rows)).toBe(rows[1]);
  });

  it("focuses the first item of a menu with no choice in it", () => {
    const rows = [item(), item()];
    expect(initialMenuItem(rows)).toBe(rows[0]);
  });

  it("has nothing to focus in an empty menu", () => {
    expect(initialMenuItem([])).toBeNull();
  });
});

describe("MENU_ITEM_SELECTOR", () => {
  it("reaches the menu items and the plain buttons of the account menu", () => {
    for (const part of ['[role="menuitem"]', '[role="menuitemradio"]', "button", "a[href]"]) {
      expect(MENU_ITEM_SELECTOR).toContain(part);
    }
  });
});

describe("menuTakesEscape", () => {
  const menu = { name: "account" };
  const language = { name: "language" };

  it("closes the menu when the press is inside it", () => {
    expect(menuTakesEscape("Escape", false, menu, menu)).toBe(true);
  });

  it("closes the menu, not the phone drawer, when focus is outside every menu", () => {
    // Focus in the drawer, on the button or on the page: the menu is drawn
    // over the drawer, so it is the one that closes.
    expect(menuTakesEscape("Escape", false, null, menu)).toBe(true);
  });

  it("leaves a press inside the language list to the language list", () => {
    expect(menuTakesEscape("Escape", false, language, menu)).toBe(false);
  });

  it("leaves a press something above has already taken", () => {
    expect(menuTakesEscape("Escape", true, menu, menu)).toBe(false);
  });

  it("is only about Escape", () => {
    for (const key of ["Enter", "Tab", "ArrowDown", "a"]) {
      expect(menuTakesEscape(key, false, menu, menu), key).toBe(false);
    }
  });
});

describe("openingFocus", () => {
  const menu = { getAttribute: () => null, menu: true };
  const item = (checked?: boolean) => ({
    getAttribute: (name: string) => (name === "aria-checked" && checked !== undefined ? String(checked) : null),
  });

  it("focuses the opening item when there is one", () => {
    const rows = [item(false), item(true)];
    expect(openingFocus(rows, menu)).toBe(rows[1]);
  });

  it("focuses the menu itself while it has no item, so focus does not stay on the button", () => {
    expect(openingFocus([], menu)).toBe(menu);
  });
});
