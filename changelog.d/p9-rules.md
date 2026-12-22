### Fixed

- **Blocking checks and Deprecations show no button that would be refused.** Adding, editing,
  switching off, deleting and scanning need a global administrator; anybody else now sees the
  lists, a line saying who can change them, and no write control. A refusal that still happens is
  said in that sentence instead of "Admin scope required".
- **Approving or rejecting the open rule or memory in the Pending list opens the next one.** The
  panel used to stay on the item that had just left the list and said it no longer existed.
- **The Rules pages are titled by what is open.** The heading reads Rules, Memories, Blocking
  checks or Deprecations, the same word as the current entry of the strip below it.
- **The Scope picker of Rules and Memories sits on the row of the kind strip.** Beside the title it
  left the title three letters wide at 768px.
- **The Rules, Memories, Blocking checks and Deprecations strip moves with the arrow keys,** and on
  a phone it, and the section tabs above it, scroll the current entry into view instead of
  cutting it to "Mem".
- **A long rule, check or symbol name wraps in the side panel's title** instead of being cut, so it
  can be read in full on a phone.
- **The room in the review prompt says what it counts.** On a repository's memories it notes that
  the workspace memories are included, which is why it is not empty when the list is.
- **The first-use text of Memories no longer points at a button above it**, and the locked page
  says what Memories are instead of saying twice who may open them.
- **An optional field says "Optional" once.** The labels of rule files and examples, a check's
  description, a deprecation's replacement and a memory's directory no longer add "(optional)",
  the replacement field gains the tag, and a check's severity reads Error or Warning, not "error"
  or "warn".
- **The ways to add a rule that need a repository can be reached from the keyboard.** They were
  skipped by the arrow keys, so their note "Choose a repository in Scope first" was never heard.
- **The rule library keeps "Add selected" on screen.** On a phone the dialog fills the screen and
  only the list scrolls, instead of a shorter dialog whose buttons came after every rule.
- **Tables of rules, memories, checks and deprecations fit between 768 and 1279px.** The secondary
  columns (severity, source, effect, replacement, removal date) wait for a wider screen, so the
  name and the state are visible without scrolling sideways.
- **Ukrainian Memories say "робочий простір" like the rest of the page**, and the "Deprecate a
  symbol" dialog has a description of its own instead of its title read twice.
- **At 768px the tables of rules, memories, checks and deprecations show their state column.** The
  name column was as wide as the name, up to 40rem; below 1280px it now takes the room the other
  columns leave and cuts the name there.
- **Closing the panel or searching while an approval is being saved is kept.** When the answer came
  back, the panel reopened on the next rule or memory and the search was undone.
- **An empty Blocking checks or Deprecations list no longer tells a non-administrator to add one.**
  It says what the list is for; the line above it says who can change it.
