### Fixed

- **A field you tab to is no longer hidden under the Save bar.** While the bar is shown, the page reserves its
  height at the bottom and scrolls a covered field into view; Models and providers does the same for its own bar.
- **Screen readers hear what changed, once.** Answers in Ask announce "Answering" and "Answer ready" instead of
  nothing or every token; the first unsaved change, copy results, test and verify results, a review's running
  stage and run state, filtered counts and loading states are spoken; error details can be reached and read.
- **The diff viewer works from the keyboard and without colour.** Arrow keys move between files, `n` and `p`
  between changes, and added and removed lines are named in words; line numbers are no longer read as content.
- **Buttons and fields say what they are for.** Icon buttons, Connect and Replace token per host, provider
  buttons, Remove route, selects on Repositories and Pull requests, and the fields of Models and providers have
  names that match their labels; errors are tied to their fields.
- **Focus stays where you were after an action.** Closing a finding, cancelling a price edit, deleting a route
  or channel, clearing a selection, saving or discarding settings, and the Send/Stop button in Ask no longer drop
  focus to the page.
- **Small targets are at least 24px.** Checkboxes in the repository table, finding marks in the diff, tag remove
  buttons, the header's back link and small link buttons.
- **The GitLab mark is readable.** Its letters are dark on orange (4.9:1) instead of white (3.6:1).
