### Changed

- **Connections and Notification channels are now lists of rows with dialogs and side panels, not
  permanent forms.** Each code host (GitHub, GitLab, Bitbucket) is a row that shows its status, with
  a Connect or Replace token dialog, a Verify action and a collapsed list of the permissions the
  token needs. The webhook setup for the code hosts has moved here from Review runs. Notification
  channels is a table with a menu on each row, a dialog to add a channel and its routes, and the
  Slack, Discord and Google Chat instructions moved here from Alerts. The empty state has one New
  channel button. A host's 403 reply no longer shows as an expired token. If routes or webhook
  status fail to load, the page says so and offers Retry.
