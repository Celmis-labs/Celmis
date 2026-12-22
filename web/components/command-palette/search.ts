/**
 * What the palette shows for what was typed, kept free of React so it can be
 * tested in plain node: matching and ranking, the groups and their order, the
 * arrow keys, and whether a key press is the shortcut at all.
 */

import { normalizeText } from "@/lib/pr-search";

export type PaletteGroupId = "pages" | "repos" | "prs";

export type PaletteItem = {
  /** Unique across groups: it becomes the option's DOM id suffix. */
  id: string;
  group: PaletteGroupId;
  label: string;
  /** Other names the thing goes by, matched as strongly as the label and not
   *  shown: the sidebar calls a section's first page by the section's name. */
  aliases?: readonly string[];
  /** Secondary text, shown muted after the label and searched too. */
  hint?: string;
  /** More text to search on that is not shown (a route, a slug). */
  keywords?: readonly string[];
  /** Where Enter goes: an in-app route. */
  href: string;
};

const NO_MATCH = Number.POSITIVE_INFINITY;

/** True when `needle` starts at the beginning of a word of `hay`. */
function wordPrefix(hay: string, needle: string): boolean {
  let from = 0;
  for (;;) {
    const i = hay.indexOf(needle, from);
    if (i < 0) return false;
    if (i === 0 || !/[\p{L}\p{N}]/u.test(hay[i - 1])) return true;
    from = i + 1;
  }
}

function scoreName(name: string, word: string): number {
  const text = normalizeText(name);
  if (text === word) return 0;
  if (text.startsWith(word)) return 1;
  if (wordPrefix(text, word)) return 2;
  if (text.includes(word)) return 3;
  return NO_MATCH;
}

function scoreWord(item: PaletteItem, word: string): number {
  const named = Math.min(
    scoreName(item.label, word), ...(item.aliases ?? []).map((a) => scoreName(a, word)));
  if (named !== NO_MATCH) return named;
  const hint = normalizeText(item.hint ?? "");
  if (wordPrefix(hint, word)) return 4;
  if (hint.includes(word)) return 5;
  if ((item.keywords ?? []).some((k) => normalizeText(k).includes(word))) return 6;
  return NO_MATCH;
}

/** The repository's own page. */
export function repoHref(slug: string): string {
  return `/repositories/${encodeURIComponent(slug)}`;
}

export function queryWords(query: string): string[] {
  return normalizeText(query).split(/\s+/).filter(Boolean);
}

/** How well `item` matches (lower is better), or Infinity when some word of
 *  the query is found nowhere in it. Summed over the words: the name itself
 *  beats the start of the name, which beats the start of a word in it, a
 *  substring, the hint, and last the hidden keywords. */
export function scoreItem(item: PaletteItem, words: readonly string[]): number {
  let score = 0;
  for (const word of words) {
    const s = scoreWord(item, word);
    if (s === NO_MATCH) return NO_MATCH;
    score += s;
  }
  return score;
}

/** Matches for `query`, best first; equal scores keep the incoming order.
 *  Case- and accent-insensitive. An empty query returns `items` unchanged. */
export function rankItems<T extends PaletteItem>(items: readonly T[], query: string): T[] {
  const words = queryWords(query);
  if (words.length === 0) return [...items];
  const scored: Array<{ item: T; score: number; i: number }> = [];
  items.forEach((item, i) => {
    const score = scoreItem(item, words);
    if (score !== NO_MATCH) scored.push({ item, score, i });
  });
  scored.sort((a, b) => a.score - b.score || a.i - b.i);
  return scored.map((s) => s.item);
}

export type PaletteGroup = { id: PaletteGroupId; items: PaletteItem[] };

/** Rows drawn per group. The rest is reached by typing more. */
export const GROUP_LIMIT: Record<PaletteGroupId, number> = { pages: 8, repos: 6, prs: 6 };

/**
 * The groups to draw, in a fixed order (pages, repositories, pull requests),
 * empty ones left out.
 *
 * - `pages` and `repos` are whole lists, matched and ranked here. Before
 *   anything is typed `pages` is expected to be the short list (the section
 *   landing pages) and is shown whole.
 * - `prs` was searched by the server, which looks at fields this client does
 *   not hold; it is shown as it came, only capped.
 */
export function buildGroups(
  source: { pages: readonly PaletteItem[]; repos: readonly PaletteItem[]; prs: readonly PaletteItem[] },
  query: string,
): PaletteGroup[] {
  const typed = queryWords(query).length > 0;
  const groups: PaletteGroup[] = [
    {
      id: "pages",
      items: typed ? rankItems(source.pages, query).slice(0, GROUP_LIMIT.pages) : [...source.pages],
    },
    { id: "repos", items: rankItems(source.repos, query).slice(0, GROUP_LIMIT.repos) },
    { id: "prs", items: source.prs.slice(0, GROUP_LIMIT.prs) },
  ];
  return groups.filter((g) => g.items.length > 0);
}

/** The options in the order the arrow keys walk them. */
export function flattenGroups(groups: readonly PaletteGroup[]): PaletteItem[] {
  return groups.flatMap((g) => g.items);
}

export type PaletteStep = {
  active: number;
  /** Open the row at `active`. */
  pick: boolean;
  /** The key was used: the caller calls preventDefault. */
  handled: boolean;
};

/** What a key does in a list of `count` options. Arrows wrap; Home and End
 *  jump (with Ctrl or Cmd held, by the caller, so the caret keys still work
 *  in the field); Enter opens the highlighted row. Escape is not here: it
 *  belongs to the dialog. */
export function paletteStep(key: string, active: number, count: number): PaletteStep {
  const idle = { active, pick: false, handled: false };
  if (count <= 0) return key === "ArrowDown" || key === "ArrowUp" ? { ...idle, handled: true } : idle;
  const at = Math.min(Math.max(active, 0), count - 1);
  switch (key) {
    case "ArrowDown":
      return { active: (at + 1) % count, pick: false, handled: true };
    case "ArrowUp":
      return { active: (at - 1 + count) % count, pick: false, handled: true };
    case "Home":
      return { active: 0, pick: false, handled: true };
    case "End":
      return { active: count - 1, pick: false, handled: true };
    case "Enter":
      return { active: at, pick: true, handled: true };
    default:
      return idle;
  }
}

/**
 * Which row is highlighted. The highlight is kept as the row's id, not as a
 * position: the pull-request answer arrives after the pages and repositories
 * are drawn, and a position would then name whatever row moved into it. A row
 * that is gone (the answer replaced it) hands the highlight back to the first
 * row, which is also where typing puts it (`key` null).
 */
export function activeIndex(options: readonly PaletteItem[], key: string | null): number {
  if (key === null) return 0;
  const at = options.findIndex((o) => o.id === key);
  return at < 0 ? 0 : at;
}

/**
 * What Enter does now.
 *
 *   go    open the highlighted row
 *   wait  the rows are not the answer to what was typed yet: open the row
 *         highlighted once they are
 *   none  nothing to open
 *
 * Pages and repositories are matched here, against the field as it is, so
 * their rows are always the answer. Pull requests are searched by the server
 * once typing pauses, and until that answer is in, the rows shown are the
 * previous one: Enter on such a row, or Enter while nothing is shown yet,
 * would open a pull request that does not match, or nothing at all.
 */
export function enterAction(
  item: PaletteItem | undefined,
  state: { prsSettled: boolean; reposSettled: boolean },
): "go" | "wait" | "none" {
  const settled = state.prsSettled && state.reposSettled;
  if (!item) return settled ? "none" : "wait";
  if (item.group === "prs" && !state.prsSettled) return "wait";
  return "go";
}

/**
 * What a waiting Enter (enterAction "wait") was pressed on: the row the
 * reader chose with the arrows or the pointer (`key`), or null when they
 * chose none and the highlight was only the first row, where typing puts it.
 * A chosen row that is no longer drawn is not a choice either: the highlight
 * shown then was the first row (activeIndex).
 */
export type WaitingEnter = { key: string | null };

export function waitingEnter(options: readonly PaletteItem[], key: string | null): WaitingEnter {
  return { key: key !== null && options.some((o) => o.id === key) ? key : null };
}

/**
 * The row a waiting Enter opens once the answer is in, or undefined for none.
 * With no row chosen it is the first row of the answer, the one Enter opens
 * after typing. A chosen row has to be in the answer: if the answer dropped
 * it, Enter is cancelled rather than turned into a press on some other row
 * the reader never picked.
 */
export function settledEnter(
  options: readonly PaletteItem[], waiting: WaitingEnter,
): PaletteItem | undefined {
  if (waiting.key === null) return options[0];
  return options.find((o) => o.id === waiting.key);
}

/**
 * Is this key press the palette's shortcut? Cmd+K or Ctrl+K, nothing else
 * held.
 *
 * Two places keep the keys for themselves. In a rich-text region Cmd/Ctrl+K
 * means "insert a link". And on Apple systems Ctrl+K in a text field deletes
 * to the end of the line, a habit people have in every other field they type
 * in; there only Cmd+K opens the palette.
 */
export function isPaletteShortcut(
  e: {
    key: string; code?: string; metaKey: boolean; ctrlKey: boolean; altKey: boolean;
    shiftKey: boolean;
  },
  where: { apple: boolean; textField: boolean; richText: boolean },
): boolean {
  // The physical key as well as the letter: on a Ukrainian or Greek layout the
  // key that prints K reports another letter, and the shortcut is the key.
  const isK = e.key.toLowerCase() === "k" || e.code === "KeyK";
  if (!isK || e.altKey || e.shiftKey) return false;
  if (e.metaKey === e.ctrlKey) return false; // neither, or both
  if (where.richText) return false;
  if (e.ctrlKey && where.apple && where.textField) return false;
  return true;
}

/**
 * What the window does with a key press: open or close the palette, swallow
 * it, or leave it alone. A held Cmd/Ctrl+K auto-repeats; only the first press
 * toggles, or the palette would flicker open and shut for as long as the keys
 * are down. The repeats are still the shortcut's, so they are swallowed and
 * the browser's own Ctrl+K (its search bar) does not take over.
 */
export function paletteShortcutAction(
  e: Parameters<typeof isPaletteShortcut>[0] & { repeat?: boolean },
  where: Parameters<typeof isPaletteShortcut>[1],
): "toggle" | "swallow" | null {
  if (!isPaletteShortcut(e, where)) return null;
  return e.repeat ? "swallow" : "toggle";
}

/**
 * Does this key press belong to an input method (IME) composing text? Then
 * Enter and the arrows are the IME's, not the list's. `isComposing` alone is
 * not enough: WebKit sends the Enter that commits a conversion after
 * `compositionend`, with `isComposing` false and the legacy `keyCode` 229
 * ("processed by the IME"), and that Enter would open the highlighted row.
 */
export function isComposingKey(e: { isComposing: boolean; keyCode: number }): boolean {
  return e.isComposing || e.keyCode === 229;
}
