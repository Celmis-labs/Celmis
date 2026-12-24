### Added

- **A task can be held to L1 or L2 instead of the workspace's level.** Set it when the task is
  created, or later with `POST /api/factory/tasks/{id}/autonomy`; `null` goes back to the
  workspace's. Only the workspace owner sets it, a complex task's steps follow their task, and
  the hard stops hold at every level. Every read of a task says its level and where it comes
  from, and each change is in the task's history and the audit log.
