### Fixed

- **A model provider outage no longer uses up a task's attempts.** A run that ends because the
  provider's API could not be reached or was down (a failed connection, a 5xx, 429 or 529) is
  the machine's failure: the next run waits 1, 2, 4 … minutes, at most 30, and the task goes on
  once the provider answers. Before, four such runs in twenty minutes failed the task, and it
  waited for a person. Eight in a row, about two hours, still fail it, saying why.
