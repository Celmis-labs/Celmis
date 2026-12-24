### Fixed

- **A task tried again from its implementation goes on from the work it ran out of budget on.**
  It used to start again from nothing, so raising the run budget and trying again lost every
  budget step before. Now the first attempt is handed that work, up to 400 KB, and a failed task
  keeps it until it is tried again.
- **A finished complex task is shown against its steps' limit even when runs share a timestamp.**
  Of runs made in the same instant, the parent's could be taken as the last, so the page showed
  the limit the task decomposed under.
