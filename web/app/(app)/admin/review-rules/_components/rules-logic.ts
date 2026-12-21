/**
 * The plain logic behind the four "Rules" pages (rules, memories, blocking
 * checks, deprecations): the search box that follows the URL, the state
 * filter, and paging. No React in here, so vitest can run it without a DOM.
 */

// ─── a search box that is also a URL parameter ──────────────────────────

/** How long typing must pause before the text is written to the URL. */
export const SEARCH_DELAY_MS = 250;

/**
 * `text` is what the box shows. `pending` means the person typed and the
 * text is not in the URL yet. `awaiting` lists the values already written to
 * the URL whose echo (the URL changing back to them) has not arrived yet:
 * without it, the late echo of an older value would overwrite newer typing.
 * `seenUrl` is the last URL value the state has looked at.
 */
export type SearchState = {
  text: string;
  pending: boolean;
  awaiting: readonly string[];
  seenUrl: string;
};

export type SearchAction =
  | { type: "type"; text: string }
  | { type: "committed"; text: string }
  | { type: "url"; url: string };

export function initialSearch(url: string): SearchState {
  return { text: url, pending: false, awaiting: [], seenUrl: url };
}

export function reduceSearch(state: SearchState, action: SearchAction): SearchState {
  switch (action.type) {
    case "type":
      return { ...state, text: action.text, pending: true };
    case "committed":
      // Writing the value the URL already has changes nothing, so no echo
      // will come (unless an earlier write is still on its way).
      if (action.text === state.seenUrl && state.awaiting.length === 0) {
        return { ...state, pending: false };
      }
      return { ...state, pending: false, awaiting: [...state.awaiting, action.text] };
    case "url": {
      const url = action.url;
      if (url === state.seenUrl) return state;
      // Typing is in progress: the box is the truth, whatever the URL says.
      if (state.pending) return { ...state, seenUrl: url };
      const at = state.awaiting.indexOf(url);
      // The echo of something this box wrote: keep what is shown.
      if (at >= 0) return { ...state, seenUrl: url, awaiting: state.awaiting.slice(at + 1) };
      // Anything else came from outside (Clear all, Back): the box follows.
      return { text: url, pending: false, awaiting: [], seenUrl: url };
    }
  }
}

// ─── the state filter ───────────────────────────────────────────────────

/** One order for every kind: what is in force, what waits, what was turned
 *  down, then everything. */
export const STATE_FILTERS = ["active", "pending", "rejected", "disabled", "all"] as const;
export type StateFilter = (typeof STATE_FILTERS)[number];

/** What rules and memories can be: in force, waiting, turned down. */
export const PROPOSAL_STATES: readonly StateFilter[] = ["active", "pending", "rejected", "all"];
export type ProposalFilter = Exclude<StateFilter, "disabled">;

/** What a blocking check can be: on or off. */
export const SWITCH_STATES: readonly StateFilter[] = ["active", "disabled", "all"];

/** The filter named in the URL, or "active" when it is missing or not one
 *  this kind has. */
export function toStateFilter(
  value: string,
  allowed: readonly StateFilter[] = PROPOSAL_STATES,
): StateFilter {
  return (allowed as readonly string[]).includes(value) ? (value as StateFilter) : "active";
}

/** Rows whose searchable text contains every word of the query. */
export function matchesQuery(haystack: string, query: string): boolean {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return true;
  const text = haystack.toLowerCase();
  return words.every((w) => text.includes(w));
}

// ─── paging ─────────────────────────────────────────────────────────────

export const PAGE_SIZE = 50;

export type Page<T> = {
  rows: T[];
  page: number;
  pages: number;
  from: number;
  to: number;
  total: number;
};

/** The rows of one page. A page past the end is the last page. */
export function paginate<T>(rows: readonly T[], page: number, size = PAGE_SIZE): Page<T> {
  const total = rows.length;
  const pages = Math.max(1, Math.ceil(total / size));
  const at = Math.min(Math.max(0, page), pages - 1);
  const start = at * size;
  const slice = rows.slice(start, start + size);
  return {
    rows: slice,
    page: at,
    pages,
    from: total === 0 ? 0 : start + 1,
    to: start + slice.length,
    total,
  };
}

/** The calendar day of an ISO timestamp ("2027-01-01T00:00" -> "2027-01-01"). */
export function isoDay(value: string | null | undefined): string {
  return value ? value.slice(0, 10) : "";
}

/** The filter of a list whose rows are proposed and approved. */
export function toProposalFilter(value: string): ProposalFilter {
  return toStateFilter(value, PROPOSAL_STATES) as ProposalFilter;
}
