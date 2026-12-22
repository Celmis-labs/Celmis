### Fixed

- **Inviting from your own personal workspace no longer logs a refused
  request.** Opening Invite people there asked the server whether a seat was
  free, which it answers only in a team workspace, and the browser console
  showed a 403. The page no longer asks there.
