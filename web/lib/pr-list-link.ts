/**
 * A link to one pull request on /pull-requests, and the filters that link
 * sets when the page opens it.
 *
 * There is no page per pull request: the list is where a PR's reviews, issues
 * and pause control live. A link to "this PR" is the list narrowed to it, its
 * repository and its number, with every other filter off so nothing hides it.
 * The server's search takes "#123" as the number (it drops the "#"), and the
 * field shows it the way the row does.
 */

export type PrListFilters = { q: string; repo: string };

export function pullRequestListHref(pr: { repo: string; number: number }): string {
  const query = new URLSearchParams({ repo: pr.repo, q: `#${pr.number}` });
  return `/pull-requests?${query.toString()}`;
}

/** What the list starts filtered by, read from its URL. Missing keys are no
 *  filter. */
export function pullRequestListFilters(
  search: URLSearchParams | { get(key: string): string | null } | null | undefined,
): PrListFilters {
  return {
    q: search?.get("q") ?? "",
    repo: search?.get("repo") ?? "",
  };
}
