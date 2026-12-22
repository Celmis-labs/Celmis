/**
 * A link to one pull request on /pull-requests, and the filters that link
 * sets when the page opens it.
 *
 * There is no page per pull request: the list is where a PR's reviews, issues
 * and pause control live. A link to "this PR" is the list narrowed to it, its
 * repository and its number, with every other filter off so nothing hides it.
 * The number is a filter of its own (`number`, matched exactly by the server):
 * the search text "#42" alone would also find every PR with 42 in its title
 * ("Bump to 1.42") or in its author's name. The search field shows "#42",
 * the way the row names it, so the reader sees what narrows the list; editing
 * the field drops the exact number and searches what is typed.
 */

export type PrListFilters = { q: string; repo: string; number: number | null };

export function pullRequestListHref(pr: { repo: string; number: number }): string {
  const query = new URLSearchParams({ repo: pr.repo, number: String(pr.number) });
  return `/pull-requests?${query.toString()}`;
}

/** What the list starts filtered by, read from its URL. Missing keys are no
 *  filter; a number that is not a whole number above zero is none either. */
export function pullRequestListFilters(
  search: URLSearchParams | { get(key: string): string | null } | null | undefined,
): PrListFilters {
  const raw = search?.get("number") ?? "";
  const number = /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(Number(raw)) ? Number(raw) : null;
  return {
    q: number !== null ? `#${number}` : (search?.get("q") ?? ""),
    repo: search?.get("repo") ?? "",
    number,
  };
}

/** Where the open list stands with its link: the query string it last
 *  handled, and whether it is taking the link off the URL itself. */
export type ListLinkState = { seen: string; leaving: boolean };

/**
 * What the open page does when it renders with query string `key`.
 *
 *   null   nothing changed
 *   apply  true: a link was followed (the palette, from this very page):
 *          take the filters it names and clear the others
 *   apply  false: the page took the link off the URL itself, because the
 *          reader changed a filter (`leaving`): their filters stay
 *
 * Taking the link off is what lets the same link work a second time. The
 * page does not write its filters into the URL, so without it, picking the PR
 * the list is already narrowed to (and has since been filtered away from)
 * would push the very URL that is already there, and nothing would change.
 */
export function listLinkStep(
  state: ListLinkState, key: string,
): { next: ListLinkState; apply: boolean } | null {
  if (key === state.seen) return null;
  return { next: { seen: key, leaving: false }, apply: !state.leaving };
}
