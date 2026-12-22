### Added

- **Switch the Software Factory off for one workspace.** The workspace's owner, or the
  superadmin, can switch the factory off from the Factory page. Every run in the workspace stops
  at once, with what the agent had written so far kept, and no new task or run starts there until
  it is switched on again; the page says who switched it off and when. Both changes are in the
  audit log. The operator's instance-wide switch is unchanged.

- **A run on a local model carries a quality note.** When an engine ran on a model you host
  yourself, reached through the proxy, the run's page and its task's page say plainly that such
  models are noticeably weaker on multi-step tasks over several files and suit small tasks best.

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
