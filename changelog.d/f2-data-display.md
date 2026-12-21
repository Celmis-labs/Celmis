### Added

- **The data-display building blocks for the page redesign now exist, but no page uses them yet.**
  DataTable (sorting, selection with a bulk bar, row menus, groups, pagination, loading/empty/error
  states, keyboard control and a two-line phone layout), FilterBar with SearchField and URL-kept
  filters, SidePanel, StatTile, KeyValueList, DetailRail, Tag and counts on SegmentedControl can be
  seen in both themes on the hidden /ui-kit/data page. Existing pages look and behave as before.

### Fixed

- **On a phone, Tab stays inside the side panel.** Below 768px the panel covers the whole screen,
  so it is now a modal dialog there: the page under it is inert and Tab and Shift+Tab cycle
  through the panel's own controls instead of reaching footer links and the agent button that
  cannot be seen. The cycle takes every stop the browser does, a scrolling body with only text in
  it included, and skips the tabs of a tab row that Tab passes over, so the footer actions stay
  reachable with Tab. Toasts stay readable and dismissable. From 768px the panel is non-modal as
  before, and the list beside it keeps working. Turning an iPad or zooming across 768px while the
  panel is open keeps focus where it was, in a half-typed field too.
- **Toasts no longer cover a side panel's header.** While a side panel is open they open at the
  bottom-left, just above the panel's footer as it is measured, so footer buttons that wrap to a
  second row stay clear too. At the top-right a "Rule saved" sat on the panel's title,
  previous / next and Close buttons until it timed out. With no side panel open they stay at the
  top-right, clear of the agent chat panel and its composer at the bottom.
- **A key/value list keeps its gap to the next heading.** In a side panel the last row ("Added by")
  touched the heading after it ("Instructions") and read like another key; the list's own `m-0`
  overrode the spacing of the panel around it.
