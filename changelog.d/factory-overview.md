### Added

- **The Software Factory opens on an overview.** A strip says how many
  decisions wait for you, what runs (on the server and on developers'
  machines), what is blocked, and what the week cost against its cap, with
  runs on a person's own subscription counted apart. Under it, the lists
  themselves, each line a link to its task. Complex tasks come next, each on
  one card: where it is on the way to production (research, deciding,
  building with steps merged of all, review, merging, deploying, checking in
  production, done or rolled back), its autonomy level, a hard stop that
  holds it, time left as a range with the expected wait for people, money
  spent against its cap, blockers and last activity. Other tasks keep the
  filtered table in a tab beside them. A server without complex tasks shows
  the strip and the table. The engine for server runs is chosen under
  Settings, not above the work.
- **A complex task has a page of its own.** The stages by name, then what
  needs you next, what runs now and the steps in the order they merge. The
  research and the decisions (ADRs) are a tab away, and the task's own gates
  and runs are under Log. A rail keeps decisions, blockers (with who takes
  the next step), nuances and docs, a few lines each. When the task itself
  waits for you (the agent's questions, its spec, its steps), the form comes
  first on the overview, "Now" says what it waits for, and the blocker's link
  leads to it. The goal reads as the markdown it was written in, folded when
  long.
  Approve and Reject stay at the bottom of the window while a long spec or
  list of steps is read; a spec written again after review leads with its
  "Changes after review", marked; and a list in the rail whose lines share
  one next step says it once.
- **A merged task says what happens to its deploy.** Under its title: what
  was merged into which branch (with the pull request), and whether Celmis
  waits for the deploy, follows it, saw it done or saw it fail, with the
  revert pull request Celmis opened for a person to merge. Superseded and
  rejected ADRs sit after the ones in force, struck through, and the
  Decisions tab counts only those in force; a step keeps its number from the
  plan.
- **A step of a complex task shows what holds it.** A hard stop (a
  protected path, a CI file, a secret, the budget, a policy) is marked on its
  line, and a step that waits to start again, failed or was cancelled says
  why: one whose files overlap a sibling's starts again from the new base once
  that one merges, and the sibling joins what it waits for.
- **A complex task starts from the New task form and is decided in two
  places.** A box on the form makes the task complex: it runs through a
  spec and steps to a verified deploy. The spec (context, research,
  decisions) waits for your approval first on its page; then the steps the
  plan splits it into, each with what it waits for and its repositories,
  the docs step last. Approving them makes each step a task, and a step's
  page leads back to its complex task. A plan of no steps cannot be
  approved.
- **Request changes on an open pull request.** A reviewer of the task's
  repositories says in words what to change; the agent reworks the same
  branch and the same pull request gets a new commit on top, with no force
  push. A pull request that changed meanwhile is read again rather than
  asked about blind.
- **A failed task can be run again.** Beside its error on the task page:
  Try again, which plans it again, and, while the approved plan still holds
  for its text, From implementation. A failed run in the overview's Blocked
  list offers Try again on its line.

### Fixed

- **A page header with many actions keeps its title readable.** The actions
  take at most 60% of the row and wrap, right-aligned, instead of squeezing
  the title to a syllable a line.
