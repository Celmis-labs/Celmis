### Changed

- **Members and teams is one page with Members, Teams and Invitations tabs.** People are in a
  table on arrival, and inviting, changing a role, removing someone and deleting the workspace
  each have their own dialog or menu. Code access lists its rules as a table edited in one dialog
  and says what a repository with no rule defaults to. Sharing dims an expired share and opens a
  share's details in a side panel.

### Fixed

- **Code access tells a member or editor whom to ask.** The page was the administrator's page
  with an empty list and a New rule button that could only fail, and it asked the server for the
  repositories without a rule, which it refuses them. It now says that code access is for owners
  and admins of the workspace and asks an owner or admin for the change, and it asks the server
  nothing until it knows the role.
- **Code access names a repository the same way in its table and in the rule dialog**, by its full
  name (`upload/demo-shop`), not by its slug in one and its full name in the other.
- **Deleting a team no longer asks the server for that team again.** The team leaves the list at
  once and its own requests are dropped, so there is no 404 and no console error per deleted team.
- **The installation administrator is told where to add the sharing licence.** In a build without
  it, a global administrator was told to ask an administrator; Sharing now says to add a licence
  key that grants sharing on System status, with a button that goes there.
- **Closing the invitation link puts focus back on Invite people.** The link replaced the form in
  a second dialog, so focus fell to the page when it closed. It now shows in the same dialog.
- **An email address the server refuses is said under the field.** A test or reserved domain
  (such as `example.test`) used to give a toast with the server's validation text; the dialog now
  says the address cannot receive an invitation and suggests creating a link instead.
- **The Invitations tab counts the invitations still waiting.** Accepted and expired ones stay in
  the list but no longer make the count, so two accepted invitations no longer read as two open.
- **Revoking an invitation says Revoke.** The confirmation is titled "Revoke this invitation?" and
  its button says "Revoke invitation", as the menu does, instead of "Remove".
- **On a phone an invitation card shows its state, its uses and when it ends**, so an expired
  invitation no longer looks like a pending one.
- **"Joined … as …" is shown after accepting an invitation.** The toast fired just before the full
  page load that opens the dashboard and was thrown away with it. It is now kept for the tab and
  shown once by the dashboard, with the workspace's name rather than its slug.
- **Code access and Sharing say so when your role cannot be read.** If the request for your
  workspace membership failed, an owner or admin who is not a global administrator saw a loading
  block that never ended. The pages now show the error with a Retry button.
- **A member or editor is told whom to ask once.** Under "Ask an owner or admin of this workspace"
  Code access and Sharing also printed "Ask a workspace administrator for access."; the second
  line is gone.
- **Sharing sends the installation administrator to System status only where a key can be added
  there.** In a build without the licence module the generic line stays, and when the licence is
  set by `CELMIS_LICENSE_KEY` or `CELMIS_LICENSE_FILE` the page says to put the key there and
  restart the API, with no button to a page that has no form.
- **The Teams tab asks the server nothing it refuses a member or editor.** It asked every visitor
  for the repositories without a code access rule, which only owners and admins are answered, so a
  member or editor got a 403 in the console on each visit. The request is now sent only once the
  role is known to be owner or admin, wherever the notice is used.
