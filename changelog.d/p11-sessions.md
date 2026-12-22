### Changed

- **Sessions is a table with filters in the URL, and a session page shows a calm, readable activity
  log.** Starting a session is a dialog, the session's facts sit in a side rail, and a dropped
  background refresh no longer replaces a running session with an error screen. Activity times are
  shown only for events seen live, and "Check a 1C file" is reachable from the Sessions menu.

### Fixed

- **The Claude connect dialog opens on Personal again.** Closing it with Escape and opening it a second
  time kept the Workspace scope picked last time; now the scope goes back to Personal with the token
  and the checkbox.
- **A subscription token pasted for the Workspace scope turns Save off and says why under the field.**
  The shared slot takes an Anthropic API key only; before, Save stayed on and the refusal came back as
  an error toast.
