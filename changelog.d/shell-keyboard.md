### Fixed

- **Ctrl+K and Teams stop knocking on doors that are locked for you.** The
  command palette no longer offers a member or an editor the Audit log, now
  that the tab row does not either, and Teams and Code access no longer ask a
  member or an editor for the count of repositories without a rule, which
  only workspace administrators may read and which answered them with a 403.
- **The workspace switcher works from the keyboard.** Opening it puts focus on
  the active workspace; the arrow keys, Home and End move between workspaces,
  and Escape or Tab closes it and puts focus back on the button. Screen
  readers hear a menu with the current workspace checked. Before, its first
  workspace was some thirty Tab presses away and Escape did nothing.
- **So does the account menu.** Focus moves into it when it opens, the arrow
  keys, Home and End move between language, theme, the navigation switch and
  Sign out, and Escape or Tab returns to the account button. Its first row
  was some twenty Tab presses away.
- **Search on a phone in the classic navigation.** The drawer now starts with
  a Search row that opens the command palette, as the new navigation's
  sidebar does. Before, a phone had no way into search at all.
- **Controls are named by what they show.** The logo link is "Celmis" without
  a label over the "Cl" mark, the account row is named by the name and email
  written on it, and the theme button by the word beside it ("Light" or
  "Dark"), so voice control and screen readers hear the words on screen.
- **Escape in a menu on a phone closes the menu, not the drawer under it.**
  With the drawer open, Escape in the workspace switcher or the account menu
  closed the drawer and left the menu on the page with focus nowhere. It now
  closes the menu and puts focus back on its button; the next Escape closes
  the drawer.
- **The workspace switcher is a menu even before its list arrives.** Opened
  before the workspaces loaded, it held only the "no workspaces" text, which a
  screen reader hears as a broken menu, and focus stayed on the button. That
  text is now a row that cannot be chosen, the menu takes focus meanwhile, and
  focus moves to the active workspace when the list comes in.
