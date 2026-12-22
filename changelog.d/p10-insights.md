### Fixed

- **Delivery's Data sources fit a phone.** The Sync now and Re-read history buttons of a
  repository wrap onto a second line instead of running past a 375-390px screen and scrolling
  the whole page sideways.
- **Every Insights chart has a table view, and its toggle says Hide table while open.** Outcomes,
  findings by severity, issues by category and size and cycle time gained the "Show as table" the
  other charts had. Every such table has a header row of real column headings, so a screen reader
  names the column of each figure.
- **A chart's description on Insights is shown in full.** It was cut to one line with the rest in
  a tooltip, which a touch screen never shows; it now wraps.
- **On the new navigation, Delivery is part of Insights.** /productivity lights the Insights tab
  and the breadcrumb reads Review › Insights; the More menu no longer lists it or takes its name.
  Someone who cannot see the Insights tab still finds Productivity under More.
- **With no repository switched on, Delivery does not also report an empty period.** The line
  "No pull requests were opened or merged and nothing was deployed in the last 30 days" is gone
  there, and each chart says it appears once a repository is switched on.
- **The phone cards of Delivery's tables name every figure.** A developer card reads "Merged 12"
  instead of a bare 12, and a pull request card says its repository and number once.
- **The Reviews subtitle names the cost only to whoever is shown it.** An editor, for whom the
  cost tile is hidden, reads "What your reviews found".
- **The Reviews subtitle no longer changes its wording as the page loads.** It names the cost
  once the figures arrive with one, at the same moment as the cost tile, instead of first reading
  "What your reviews found" to an owner or admin and then gaining "and cost".
- **Delivery's Data sources note no longer links to a page without them.** The "Review settings"
  link opened that page on General, where there is no Data sources section yet. The note now says
  the sources will move there later and are managed here until then.
