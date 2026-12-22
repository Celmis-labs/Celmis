### Added

- **Software Factory: the gates are decided on the task page.** The Plan tab, while the plan waits
  for approval, shows the files the implementation may change (the plan's own list, editable) with
  Approve (offered while the list names at least one file) and Reject (with a reason; the agent
  writes another plan). The Changes tab shows the
  protected paths a series holds back (the paths, why, and where a symlink points) with their diff
  while nothing is pushed, and otherwise the newest diff in the diff viewer with its file list;
  each waiting one has Approve and Reject (with a reason; the task is cancelled). Files whose diff
  is not shown in full are ticked one by one before Approve is offered. Every decision names the
  sha256 of the artifact shown; when the server answers 409 or 422 the page says to read the task
  again and reads it. The buttons appear only with a licence in force and the review or admin
  permission on every repository of the task: `GET /api/factory/tasks/{id}` now says
  `can_review`.

### Fixed

- **The navigation's note on the Factory grant says where it comes from** (the status document's
  `has_access`), no longer that the shell always passes false.

### Tests

- The gate client posts each decision to its route with the artifact's sha256, and 409 and 422,
  and nothing else, read as "read the task again"; the protected-paths document keeps its paths and
  symlink targets apart from its diff; a reader without the review permission is told
  `can_review: false` and the owner `true`; a page pin holds the buttons behind `can_review`.
