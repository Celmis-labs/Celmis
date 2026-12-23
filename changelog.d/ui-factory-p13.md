### Fixed

- **A finished complex task no longer reads as over its limit or minutes from
  production.** Its page and the overview show what the whole task spent,
  without the "of $…" of a limit it is no longer held to, and "Done" (or a
  dash, once rolled back or cancelled) where the time to production was.
- **The Log tab of a task lists its runs.** Each run shows its stage, attempt,
  state, where it ran, when it started, what it spent and why it ended, with a
  link to the run's own page. Before, the tab said "The log arrives with the
  pipeline" even on a merged task.
- **Factory settings say which hard stops wait for a person at L2.** At L0 and
  L1 these are protected paths, CI files, secrets, the budget and a policy
  denial. At L2 they are only secrets, the budget, a policy denial, symlinks,
  submodules and a PR head moved outside Celmis.
