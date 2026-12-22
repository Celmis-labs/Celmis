/**
 * The theme as a person chooses it: light, dark, or "match the system".
 *
 * `lib/theme.ts` keeps the rule that decides what is drawn (a saved "light" or
 * "dark" wins, no saved value follows the system). This adds the third choice
 * the sidebar's two-state button could not express: going back to no saved
 * value. Pure functions over a narrow window, so a test can fake it.
 */

import { THEME_KEY, applyTheme, DARK_QUERY, resolveTheme } from "@/lib/theme";

export type ThemeChoice = "light" | "dark" | "system";

export const THEME_CHOICES: readonly ThemeChoice[] = ["light", "dark", "system"];

/** Fired on `window` after a choice is saved, so every control in this tab
 *  re-reads it: the browser's own `storage` event only reaches other tabs. */
export const THEME_CHOICE_EVENT = "celmis-theme-choice";

/** What a saved value means as a choice. Anything but "light" or "dark" is
 *  "system", the same way `resolveTheme` reads it. */
export function themeChoiceOf(saved: string | null | undefined): ThemeChoice {
  return saved === "light" || saved === "dark" ? saved : "system";
}

export type ChoiceEnv = {
  localStorage: Pick<Storage, "getItem" | "setItem" | "removeItem">;
  matchMedia(query: string): { matches: boolean };
  document: { documentElement: { classList: { toggle(token: string, force: boolean): unknown } } };
};

/** The saved choice; "system" when none is saved or storage is blocked. */
export function readThemeChoice(env: Pick<ChoiceEnv, "localStorage"> = window): ThemeChoice {
  try {
    return themeChoiceOf(env.localStorage.getItem(THEME_KEY));
  } catch {
    return "system";
  }
}

/** Saves the choice ("system" removes the saved value) and shows it now. */
export function chooseTheme(choice: ThemeChoice, env: ChoiceEnv = window): void {
  try {
    if (choice === "system") env.localStorage.removeItem(THEME_KEY);
    else env.localStorage.setItem(THEME_KEY, choice);
  } catch {
    // Blocked storage: the choice still applies to this page.
  }
  let systemDark = false;
  try {
    systemDark = env.matchMedia(DARK_QUERY).matches;
  } catch {
    // No matchMedia: light, as the init script does.
  }
  applyTheme(resolveTheme(choice === "system" ? null : choice, systemDark), env);
}
