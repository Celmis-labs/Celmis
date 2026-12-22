### Added

- **Software Factory: the task list and the task and run pages (`/factory`, `/factory/[id]`,
  `/factory/runs/[runId]`).** Wherever the server has the factory, the new
  navigation's Factory gains a Tasks tab after Sessions (Factory still opens on Sessions), and the classic Agent section a
  "Software Factory" tab beside Sessions; the classic sidebar keeps its eleven sections. The
  navigation's Factory grant (`useFactoryAccess`, for the grant-only tabs still to come) is now
  the status document's `has_access`, asked only once such a tab exists, in the new navigation,
  on a server that reports the factory available. The list filters by
  status and repository; a task page has Plan (the newest plan and the brief, read-only), Evidence
  (the newest run's checks, with what the agent only claims kept apart and never shown as passed),
  and honest "arrives with the pipeline" states for Changes and Log, beside a panel with tracker,
  accountable person, repositories, runner, branch, pull request, budget and the run timeline. What
  is drawn follows `GET /api/factory/status` alone: no licence explains the factory and shows the
  installation id for a trial key, no access names who can grant it, a lapsed licence or a used-up
  trial keeps the history readable under a banner. "New task" (enterprise, `web/ee/factory/`) is
  offered only with a licence, access and tasks left. All strings are in the sixteen languages, and a message can carry ICU plural forms
  (`{n, plural, one {…} other {…}}`), chosen by each language's CLDR rules.
  While a trial is in force the list shows a strip with tasks used, repositories used and the end
  date, and the form counts tasks as well as repositories. The form picks repositories by the
  server's own rule (every repository the installation's tasks name plus the new ones, at most the
  limit), so while the installation is over the limit it offers none and says why. A new task reads
  "queued" until a runner holds its run. A missing task and a missing run share one page with a way
  back to the list. Below 768 px the list stacks repositories, accountable person and update time
  under the title. Closing "New task" returns focus to the button that opened it.

