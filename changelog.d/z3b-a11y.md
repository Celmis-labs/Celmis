### Fixed

- **The knowledge graph works from the keyboard and without colour.** Each note in the Links view is a link
  you can tab to and open with Enter; statuses have a shape as well as a colour; a list beside the graph names
  every note, its status and its links.
- **Focus stays where you were after an action.** Sending a reset link or an access request, signing in inside
  an invitation, opening a note in Docs, running or cancelling an assistant plan, opening a version comparison
  and a pending button (it no longer turns natively disabled) no longer drop focus to the page. A chat answer
  that finishes streaming keeps focus inside it.
- **Screen readers hear what changed, once.** The assistant says when an answer is ready, failed, stopped or
  started; background jobs in Review rules, process runs, upload phases, chart and page loading are announced;
  a chat error and a refused sign-in are announced once instead of twice.
- **Fields and buttons say what they are for.** Selects on Docs, Architecture, packs, sharing, versions, Review
  rules and MCP tokens have labels; copy, revoke, sync and remove buttons name their target; the theme toggle
  keeps its visible word in its name.
- **Nothing hides under the top bar.** A focused control or a jump to an anchor stops below the sticky top bar.
- **Insights views are links.** Reviews and Delivery are two links, so an arrow key no longer leaves the page.
- **The assistant button stays off chat pages**, where it covered the send button.
- **Review settings keep focus and name their fields.** Removing a keyword or label chip moves focus to the next
  one; Pick in Jira fields focuses the field list it opens; errors are tied to their fields; the fallback model
  says when it equals the primary; remove buttons and placeholder chips are at least 24px.
