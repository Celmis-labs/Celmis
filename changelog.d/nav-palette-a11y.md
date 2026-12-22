### Fixed

- **A pull request found in the command palette opens that pull request.** The row used to open the whole list;
  it now opens Pull requests narrowed to that pull request's repository and number, with the other filters
  cleared. Repository rows open the repository's own page.
- **Enter in the command palette opens the row you highlighted.** The highlight stays on the same row when the
  pull-request results arrive and the rows move, and Enter pressed on results from the previous search, or
  before any are shown, waits for the answer and then opens the highlighted row.
- **Every tab names its panel.** Each tab of a tab row points at its own panel, and each panel is labelled by
  its tab; the Agent page's tabs and the tabs of Add repository now have panels at all.
- **The list of repositories in the "visible to admins only" banner is readable in the light theme.** It is
  drawn in the muted text colour (5.4:1) instead of a faded warning colour (3.7:1).
