### Fixed

- **Each budget step of a server implementation is handed all the work before it.** A step that
  went on from earlier work hands back that work and its own. Past 100 KB it used to be dropped,
  so every other step started again from nothing and the task never finished. Up to 400 KB is
  now handed on. A step that adds nothing to the work so far, or whose work is too long to hand
  on, stops the task with what to do (split it, or raise the run budget), instead of spending
  run after run.
- **A finished complex task shows no time to production.** Its summary's `eta` is null once it
  is done, instead of an estimate of about a minute.
- **A finished complex task is shown against the limit its steps ran under.** Its `cap_usd` was
  the limit recorded when it decomposed, so a tree whose limit was raised later read as spent far
  past it ("$15.81 of $6.00").
- **The work so far outlives a lost run.** A budget step that was lost, or handed back nothing,
  used to end the chain: the next step started again from nothing. It now hands on what it was
  handed. A step that started from nothing while earlier work is known is weighed against that
  work, and the one that changes more lines goes on.
