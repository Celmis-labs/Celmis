/**
 * A link to one pull request on /pull-requests.
 *
 * There is no page per pull request: the list is where a PR's reviews, issues
 * and pause control live, in the side panel a row opens. A link to "this PR"
 * is the list narrowed to it, its repository and its number, with that PR's
 * panel open (`open`, the row's id). The page keeps its filters and the open
 * row in the URL, so every other filter is off and nothing hides the row.
 *
 * The number is a filter of its own (`number`, matched exactly by the
 * server): the search text "#42" alone would also find every PR with 42 in
 * its title ("Bump to 1.42") or in its author's name. Without the number the
 * PR could also sit on a later page of its repository's list, where the panel
 * would not find it.
 */

export function pullRequestListHref(pr: { id: string; repo: string; number: number }): string {
  const query = new URLSearchParams({ repo: pr.repo, number: String(pr.number), open: pr.id });
  return `/pull-requests?${query.toString()}`;
}
