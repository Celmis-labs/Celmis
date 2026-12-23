### Added

- **Switch the Software Factory off for one workspace.** The workspace's owner, or the
  superadmin, can switch the factory off from the Factory page. Every run in the workspace stops
  at once, with what the agent had written so far kept, and no new task or run starts there until
  it is switched on again; the page says who switched it off and when. Both changes are in the
  audit log. The operator's instance-wide switch is unchanged.

- **A run on a local model carries a quality note.** When an engine ran on a model you host
  yourself, reached through the proxy, the run's page and its task's page say plainly that such
  models are noticeably weaker on multi-step tasks over several files and suit small tasks best.

- **Tracker issues start factory tasks.** An issue in GitHub, GitLab, Jira Cloud, Jira Data
  Center or Linear becomes a factory task when the bot is assigned to it, the trigger label is
  added, or the bot is mentioned, by a person whose tracker account is linked to a member of the
  workspace who has factory access. People are matched by an explicit link, never by e-mail. The
  issue is read again before anything is decided, so a trigger that was already undone starts
  nothing; each webhook delivery is decided once, also after a restart; and an issue has one
  task, which a new trigger starts again only after it has finished. Only the linked members'
  text goes to the agent; an issue whose description came from somebody else waits for a member.
  GitHub and GitLab issue events arrive through the webhook the review already installs, which
  now also subscribes to issue events (an installed hook shows as outdated until it is
  repaired); Jira and Linear deliver to the factory's own webhook address, signed with the
  connection's secret.

- **Connect trackers and link people from the Factory page.** The workspace's owner, or the
  superadmin, opens "Trackers" to connect Jira Cloud, Jira Data Center, Linear, GitHub issues or
  GitLab issues: the bot's account, the trigger label, the repositories Jira and Linear tasks are
  built in, how often to read the tracker, and the bot's token and webhook secret. The token and
  the secret are stored encrypted with the workspace's other credentials, are never shown again,
  and are kept when the field is left empty; another site needs the token again. In the same
  place they link each person's tracker account to a member of the workspace. Every change is in
  the audit log.

- **Trackers without a webhook are read on a schedule.** A Linear, Jira Cloud or Jira Data Center
  connection with a polling interval is read that often for the issues handed to the bot, so a
  tracker Celmis cannot receive webhooks from still starts tasks. A tracker does not say who
  handed an issue over when it is only read, so such a task waits on the Factory page until a
  member with factory access takes it. Reading an issue again never makes a second task and
  never starts a finished one again; a webhook and the schedule seeing the same issue make one
  task.

- **The bot writes the task's progress back to the issue.** Once a member has taken a tracker
  task, the bot links the issue to the task in Celmis and comments when the plan is ready for
  review, when a pull request is opened (and links it), and when the task is merged, failed or
  cancelled, each once. It writes with the connection's token, which stays in Celmis. If the
  tracker refuses the token, the task's page says so, the workspace is notified once and the
  refusal is in the audit log; the work goes on, and nothing more is written to that task until
  the connection is saved with a new token.

- **A task follows its issue, or stops with it.** A task is tied to the issue's permanent id,
  so an issue moved to another Jira project or Linear team keeps its task, which shows the new
  key. An issue that is deleted, transferred or moved where the connection cannot read it, or
  closed before its pull request was opened, stops its task: work nobody had started is
  cancelled, an agent that is working hands back what it did first, and the task says what
  happened in the tracker. After the pull request is open, closing the issue changes nothing.
  Trackers that are read on a schedule are checked for this too.

- **Take a tracker task that waits for a member.** A task whose tracker did not say who handed
  it over, or whose description is by somebody who is not a linked member, shows on its page
  the text no agent has read yet, as plain text, with a "Take the task" button. A member with
  factory access and review rights on its repositories takes it: that text is approved exactly
  as shown, added to the task's brief, the member answers for the task, and the plan comes
  next. If the text changed in the tracker in the meantime, the page asks them to read it
  again. Taking a task is in the audit log.

### Changed

- **Stopped work is kept, not thrown away.** When a person's factory access is taken away, when
  the workspace's factory is switched off, or when the licence that grants the factory ends (a
  trial after its 14 days), a run in the server sandbox is asked to stop and hand back its work.
  What the agent wrote so far is pushed to the task's `refs/celmis/…` ref, where no CI runs, and
  the task ends cancelled with a reason that names the ref. No branch or pull request is made
  from it, and changes to protected paths are kept on the task instead of being pushed. Runs
  nobody had started are cancelled with the reason. History stays readable.
- **The end of a factory licence is handled before it comes.** In the last fifteen minutes no new
  task or run starts and running work is stopped with its work pushed; once the licence has
  ended, the tasks an agent was still working on end cancelled with the reason.
- **A Software Factory trial pauses while the server's clock is set back.** When the clock is
  more than a day behind a time the installation has already seen, every factory action and the
  factory's own background work stop, and the Factory page says the trial is paused and why.
  History stays readable, nothing of the trial is used up, and the factory comes back on its own
  once the clock is right again. A paid factory licence is not affected.

### Tests

- A clock set back more than a day pauses the factory trial on every factory route and in the
  pipeline's own check; a corrected clock turns it back on; a paid key is never asked.
- Revoking access, switching a workspace off and the licence's end each stop an implementation
  with its work pushed to its `refs/celmis/…` ref and the task cancelled with the reason; only
  the owner or the superadmin switches the factory; a run not handed back in time is cancelled;
  a runner told to stop by the instance hands back its series, and one that stops itself does not.
- The local-model quality note is drawn for the server's local-model source on the run and the
  task page, in every language.
- A GitHub or GitLab label and a Jira Cloud or Data Center assignment to the bot start one task
  for the linked member; a label by somebody not linked, or by a linked person without access,
  the bot's own comment, an assignment already undone, a redelivered or replayed delivery, a
  second trigger on a running task, a switched-off workspace and a used-up trial start nothing;
  comments from people who are not linked never reach the agent; the pipeline plans a tracker
  task; the account links' table arrives and leaves with its migration.
- GitHub and GitLab issue events reach the factory through the review receiver, verified as
  before and only on a workspace's own address; Jira deliveries to the factory's route make one
  task, a forged one is refused, and one the tracker could not answer for is answered for retry.
- Only the owner or the superadmin reads or changes tracker connections and links; no secret
  comes back in a response or an audit row; a stored token is not moved to another site; a link
  names a member of the workspace.
- A polled Linear issue handed to the bot becomes one task that waits for a member; reading it
  again, a finished task, an issue no longer handed over and an unlicensed factory start nothing;
  a connection is read only when its interval has passed.
- A tracker task is linked and told about its plan and its pull request once each; a task
  nobody has taken is not written to; a refused token marks the task, which its page shows,
  notifies the workspace once, is audited and leaves the work alone, and writing starts again
  after the connection is saved.
- A Jira issue moved to another project keeps its task under the new key; a deleted Jira
  issue, a GitHub issue transferred away and a trashed Linear issue seen by a poll stop their
  task, a held run being asked to hand its work back first; a closed issue stops its task only
  before the pull request; a tracker that cannot be asked leaves the delivery for its retry.
- A member with access takes a waiting task with the text they were shown, which is pinned and
  added to the brief; changed text, a task that is not waiting, a person without access and a
  switched-off workspace take nothing; the task page's text is in every language.
