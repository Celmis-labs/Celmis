### Added

- **A stopped complex task says why it waits.** When a step failed or was
  cancelled, or the task's money limit refuses the next run, the complex
  task's page shows a banner at the top. It names each such step with its
  reason and a "Try again" button. When the limit is the cause, it shows
  the spend against the limit and a link that opens Factory settings, where
  the workspace owner raises it. Its time to production reads "Stopped:
  waits for you" instead of an estimate, its badge reads "Stopped at
  <stage>", and the stage it stands at is drawn as waiting, not moving. In
  the overview, a failed step is under "Needs you" as "A step failed: try
  it again".
