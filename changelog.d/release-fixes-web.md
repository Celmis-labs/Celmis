### Fixed

- **Notification channels are read-only for anyone who may not change them.**
  A member or an editor was offered New channel and the whole dialog, and
  Save channel answered with the server's English "Requires owner/admin on
  this workspace" under Webhook URL, which turned red as if the URL were
  wrong. They now see the channels and their routes, a line saying that
  adding, testing and changing them is for an owner or admin, and no New
  channel, route, test or delete controls. With no channels yet, they are told
  what channels do instead of being asked to add one. If a save is refused for
  the role anyway, that is said above the buttons in your language and no
  field is marked.
- **A reset link with a short token says the link no longer works.** A token
  shorter than 16 characters showed "Could not load. Try again"; it now shows
  the same "This link no longer works" and Request a new link as any other
  dead link.
- **Forgot password names an address the server does not accept.** An address
  the browser lets through but the server refuses (someone@company,
  x@example.invalid) showed a generic "try again". It is now said under the
  email field: "Enter a full email address, such as name@company.com".
- **Blocking checks is called Blocking checks everywhere.** The breadcrumb and
  the Review tab for /admin/compliance said "Compliance" while the page
  and its own tab said "Blocking checks". They now use the page's name, in
  every language.
