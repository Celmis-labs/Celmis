### Fixed

- **A pull request found in the command palette opens that pull request.** The row used to open the whole list;
  it now opens Pull requests showing only that pull request, its repository and its exact number, with the
  other filters cleared and its side panel open. Other pull requests with the same digits in their title or
  author no longer come with it. A "Pull request: #42" filter chip says what narrows the list, and removing
  it lists the repository's other pull requests again. Picking it again after changing a filter or closing
  the panel shows it again. Repository rows open the repository's own page.
- **Enter in the command palette opens the row you highlighted.** The highlight stays on the same row when the
  pull-request results arrive and the rows move. Enter pressed on results from the previous search, or before
  any row is shown, waits for the answer and then opens that row, or the first row if you had not picked
  one. If the answer no longer has the row you picked, Enter does nothing instead of opening another row.
- **Every tab names its panel.** Each tab of a tab row points at its own panel, and each panel is labelled by
  its tab; the Agent page's tabs and the tabs of Add repository now have panels at all.
- **The list of repositories in the "visible to admins only" banner is readable in the light theme.** It is
  drawn in the muted text colour (5.4:1) instead of a faded warning colour (3.7:1).
