### Fixed

- **On a phone a section opens with its own tab in view.** The tab row
  scrolled to the current tab only once, before the tabs that depend on your
  role (Memories, Usage & cost) had arrived, so /memories and /admin/usage
  opened with their tab cut off at the right edge. The row now scrolls again
  when those tabs appear and once more when the fonts finish loading.
- **An address that does not exist keeps the app around it.** /nope or a
  mistyped repository link showed the bare "404 | This page could not be
  found" with no sidebar and no way back. Signed in, you now see the "Not
  found" state inside the app with a link to the Overview; signed out, a plain
  card with a link to sign in. It fades in like any other page.
- **A closed tooltip no longer widens the page.** An invisible tooltip near
  the right edge still took up room, so /projects scrolled sideways by 78px at
  768px. A tooltip now takes no space until you hover or focus what it
  belongs to, and it still fades in and fades out.
- **Operations offers Audit log only to the people it opens for.** A member or
  an editor saw an Audit log tab that led to a locked page, while Usage and
  cost, locked for them in the same way, was hidden. Both tabs now show only to
  someone who can manage the workspace.
