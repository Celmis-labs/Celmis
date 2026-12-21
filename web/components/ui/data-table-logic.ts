/**
 * The pure half of DataTable: which row is active, which are selected, what a
 * key does, which columns survive on a phone. No React, no DOM, so every rule
 * has a test and the component only wires events to it.
 */

// ─── active row and selection ───────────────────────────────────────────

export type TableState = {
  /** Index of the row the keyboard is on, or -1 before it has been used. */
  active: number;
  /** Where a range selection starts: the row last toggled. */
  anchor: number | null;
  selected: ReadonlySet<string>;
};

export const INITIAL_TABLE_STATE: TableState = { active: -1, anchor: null, selected: new Set() };

export type TableAction =
  | { type: "move"; delta: number; ids: readonly string[] }
  | { type: "edge"; to: "first" | "last"; ids: readonly string[] }
  | { type: "activate"; index: number }
  /** `x`: toggle the active row. */
  | { type: "toggle"; ids: readonly string[] }
  /** `Shift+x`: select everything from the anchor to the active row. */
  | { type: "range"; ids: readonly string[] }
  /** A click on a row's checkbox; with Shift it selects a range. */
  | { type: "pick"; index: number; ids: readonly string[]; shift: boolean }
  | { type: "all"; ids: readonly string[] }
  | { type: "clear" }
  /** The rows changed (page, filter, refetch): forget ids that are gone. */
  | { type: "prune"; ids: readonly string[] };

function clamp(n: number, count: number): number {
  return Math.max(0, Math.min(count - 1, n));
}

function withToggled(selected: ReadonlySet<string>, id: string): Set<string> {
  const next = new Set(selected);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  return next;
}

function withRange(selected: ReadonlySet<string>, ids: readonly string[], a: number, b: number): Set<string> {
  const next = new Set(selected);
  const [from, to] = a <= b ? [a, b] : [b, a];
  for (let i = from; i <= to; i += 1) if (ids[i] !== undefined) next.add(ids[i]);
  return next;
}

export function tableReducer(state: TableState, action: TableAction): TableState {
  switch (action.type) {
    case "move": {
      const count = action.ids.length;
      if (count === 0) return state;
      // The first press lands on the first row whichever way it points: the
      // user has not chosen a row yet, so there is nothing to move from.
      const active = state.active < 0 ? 0 : clamp(state.active + action.delta, count);
      return active === state.active ? state : { ...state, active };
    }
    case "edge": {
      const count = action.ids.length;
      if (count === 0) return state;
      const active = action.to === "first" ? 0 : count - 1;
      return active === state.active ? state : { ...state, active };
    }
    case "activate":
      return action.index === state.active ? state : { ...state, active: action.index };
    case "toggle": {
      const id = action.ids[state.active];
      if (id === undefined) return state;
      return { ...state, anchor: state.active, selected: withToggled(state.selected, id) };
    }
    case "range": {
      if (action.ids[state.active] === undefined) return state;
      const from = state.anchor ?? state.active;
      return { ...state, anchor: state.active, selected: withRange(state.selected, action.ids, from, state.active) };
    }
    case "pick": {
      const id = action.ids[action.index];
      if (id === undefined) return state;
      if (action.shift && state.anchor !== null) {
        return {
          ...state,
          active: action.index,
          anchor: action.index,
          selected: withRange(state.selected, action.ids, state.anchor, action.index),
        };
      }
      return { active: action.index, anchor: action.index, selected: withToggled(state.selected, id) };
    }
    case "all": {
      // Everything selected already means the box was pressed to undo it.
      const every = action.ids.length > 0 && action.ids.every((id) => state.selected.has(id));
      return { ...state, anchor: null, selected: every ? new Set() : new Set(action.ids) };
    }
    case "clear":
      return state.selected.size === 0 && state.anchor === null ? state : { ...state, anchor: null, selected: new Set() };
    case "prune": {
      const keep = new Set(action.ids);
      const selected = new Set([...state.selected].filter((id) => keep.has(id)));
      const active = state.active >= action.ids.length ? action.ids.length - 1 : state.active;
      if (selected.size === state.selected.size && active === state.active) return state;
      return { ...state, active, anchor: selected.size ? state.anchor : null, selected };
    }
  }
}

// ─── keys ───────────────────────────────────────────────────────────────

export type TableKeyAction = "next" | "prev" | "first" | "last" | "open" | "toggle" | "range" | "clear";

export type KeyLike = { key: string; shiftKey?: boolean; ctrlKey?: boolean; metaKey?: boolean; altKey?: boolean };

/** What a key press means to the table, or null when it is none of its
 *  business. Chords with Ctrl, Cmd or Alt are left to the browser. */
export function tableKeyAction(e: KeyLike): TableKeyAction | null {
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  switch (e.key) {
    case "ArrowDown":
    case "j":
      return "next";
    case "ArrowUp":
    case "k":
      return "prev";
    case "Home":
      return "first";
    case "End":
      return "last";
    case "Enter":
      return "open";
    case "x":
      return "toggle";
    case "X":
      return "range";
    case "Escape":
      return "clear";
    default:
      return null;
  }
}

export type TargetLike = { tagName?: string; type?: string; isContentEditable?: boolean } | null | undefined;

/** Input types that take no typed text: a checkbox or a button is not a text
 *  field, so "/" and friends pass through it. */
const NON_TEXT_INPUT_TYPES = new Set(["checkbox", "radio", "button", "submit", "reset", "image", "file"]);

/** Is the key going into a text field? The table must not take `j`, `k` or
 *  `x` from somebody typing in a search box or a cell editor. */
export function isTypingTarget(t: TargetLike): boolean {
  if (!t) return false;
  if (t.isContentEditable) return true;
  const tag = (t.tagName ?? "").toUpperCase();
  if (tag === "INPUT") return !NON_TEXT_INPUT_TYPES.has((t.type ?? "").toLowerCase());
  return tag === "TEXTAREA" || tag === "SELECT";
}

/** A control inside a row (link, button, menu trigger, checkbox): Enter and
 *  `x` belong to it, not to the row. */
export function isInteractiveTarget(t: TargetLike): boolean {
  if (isTypingTarget(t)) return true;
  const tag = (t?.tagName ?? "").toUpperCase();
  return tag === "A" || tag === "BUTTON" || tag === "INPUT";
}

// ─── sorting ────────────────────────────────────────────────────────────

export type SortDirection = "asc" | "desc";
export type SortState = { column: string; direction: SortDirection } | null | undefined;

/** The sort after pressing a column head: a new column starts ascending, the
 *  same column flips. */
export function nextSort(current: SortState, column: string, first: SortDirection = "asc"): { column: string; direction: SortDirection } {
  if (current && current.column === column) {
    return { column, direction: current.direction === "asc" ? "desc" : "asc" };
  }
  return { column, direction: first };
}

export function ariaSort(current: SortState, column: string): "ascending" | "descending" | "none" {
  if (!current || current.column !== column) return "none";
  return current.direction === "asc" ? "ascending" : "descending";
}

// ─── columns on a phone ─────────────────────────────────────────────────

export type ColumnShape = { id: string; priority?: number; mono?: boolean; cards?: "hide" };

/**
 * Below 768px a row is two lines plus a meta line. The two columns with the
 * highest priority (lowest number; ties keep their order) are the lines; the
 * mono columns that are left make the meta line, in column order. Priority
 * defaults to the column's position, so a table that sets none shows its
 * first two columns.
 */
export function pickCardColumns<C extends ColumnShape>(columns: readonly C[]): { primary?: C; secondary?: C; meta: C[] } {
  const usable = columns
    .map((c, i) => ({ c, i }))
    .filter(({ c }) => c.cards !== "hide");
  const ranked = [...usable].sort((a, b) => (a.c.priority ?? a.i + 1) - (b.c.priority ?? b.i + 1) || a.i - b.i);
  const primary = ranked[0]?.c;
  const secondary = ranked[1]?.c;
  const meta = usable.map(({ c }) => c).filter((c) => c !== primary && c !== secondary && c.mono);
  return { primary, secondary, meta };
}

// ─── groups ─────────────────────────────────────────────────────────────

export type RowGroup<T> = { key: string; rows: T[] };

/** Rows gathered under their group key, groups in first-seen order and rows
 *  in their original order inside each. */
export function groupRows<T>(rows: readonly T[], keyOf: (row: T) => string): RowGroup<T>[] {
  const order: string[] = [];
  const by = new Map<string, T[]>();
  for (const row of rows) {
    const k = keyOf(row);
    if (!by.has(k)) {
      by.set(k, []);
      order.push(k);
    }
    by.get(k)!.push(row);
  }
  return order.map((key) => ({ key, rows: by.get(key)! }));
}

/** The loading skeleton appears only after `delay` ms, so a fast response
 *  never flashes one. Pure so the rule is tested without timers. */
export function skeletonVisible(loading: boolean, elapsedMs: number, delayMs: number): boolean {
  return loading && elapsedMs >= delayMs;
}

/** The row that holds the tab stop: the active one, clamped to the rows on
 *  screen (a collapsed group can leave `active` past the end), or the first. */
export function rovingIndex(active: number, count: number): number {
  return Math.max(0, Math.min(active, count - 1));
}
