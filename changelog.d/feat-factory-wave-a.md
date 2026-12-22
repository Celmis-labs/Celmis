### Added

- **A factory task is clarified before it is planned.** With the workspace policy
  `clarify: auto` (the default) a started task first gets one read-only clarify run. When the
  agent asks nothing, the task goes straight on to its plan. When it asks, the task waits
  without holding a runner until a person answers on the task's page
  (`POST /api/factory/tasks/{id}/answers`), and the plan run reads the answers as part of the
  task. The agent's own text is never taken as an answer. `clarify: off` skips the stage.
- **Comments on a plan go back in one batch.** On the task's page a person clicks plan lines,
  writes a comment on each and sends them all at once. Each comment is
  `{quote, line, text}` on `POST /api/factory/tasks/{id}/plan/reject`. One new plan run follows,
  and its prompt holds the previous plan and every comment. A reason given on its own counts as
  one comment on the whole plan, and it no longer joins the task's text as an "answer".
- **A manual task can be edited.** The Edit button on the task's page
  (`POST /api/factory/tasks/{id}/edit`) writes a new version of the brief, and the edit is
  audited (`factory.task_edited`). While a plan waits for approval, or after it was approved
  and before Celmis applies the change, saving sends the plan back. A live implementation run
  is cancelled, and nothing it wrote is pushed. A new plan for the new text then waits for
  approval, so the old approval builds nothing. An implementation that finished before the
  edit but was not applied yet is never applied; a new one is made from the new plan. A plan
  or clarify run that was made from the old text is not used, and another run is made.
- **An issue edited in its tracker after the plan was approved sends the plan back.** A
  description edit or a new comment from a linked member changes the task's text, and the task
  goes back to plan approval the same way as a manual edit (`factory.task_text_changed`). A
  comment by someone who is not linked is not part of the task's text, so it changes nothing.

### Tests

- `tests/ee/test_the_plan_loop.py` covers each step of that loop over the real routes, with a
  server runner played by the test. It also checks that a member's comment on a Jira issue
  after the approval sends the plan back and that an unlinked person's comment changes nothing.
  The batch composer has its own vitest. Another test checks that an implementation which
  finished but was not applied before an edit is not applied or pushed after the new plan's
  approval.
