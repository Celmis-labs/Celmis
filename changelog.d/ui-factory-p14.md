### Added

- **A factory task can run at L1 or L2 instead of the workspace's level.** The
  workspace's owner picks "As the workspace", L1 or L2 when making a task, and
  can change it on the task's page. A change counts from the next gate. A
  switch to L2 asks first, with the L2 warning, and says so when the task's
  pull request is open, since L2 merges it once CI is green. The chip on a
  task names its level and where the level comes from: the task, its complex
  task or the workspace. The steps of a complex task take its level and have
  no switch.
