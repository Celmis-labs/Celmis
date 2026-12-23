### Added

- **The factory's policy is set under Settings.** The workspace's owner
  chooses how far a task goes without a person: L0 (a person approves every
  gate and merges), L1 (a diff whose checks pass needs nobody; a person
  decides a complex task's ADRs and merges) or L2 (merges on green CI and a
  clean Celmis review, follows the deploy and opens a revert pull request
  when it fails), with a warning on L2 and a note that hard stops wait at
  every level. The same form sets the language of plans, commits and pull
  requests and the budget of one run, with the task's limit it gives.
