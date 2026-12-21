import { describe, expect, it } from "vitest";

import {
  INITIAL_TABLE_STATE,
  ariaSort,
  groupRows,
  isInteractiveTarget,
  isTypingTarget,
  nextSort,
  pickCardColumns,
  rovingIndex,
  skeletonVisible,
  tableKeyAction,
  tableReducer,
  type TableAction,
  type TableState,
} from "@/components/ui/data-table-logic";

const ids = ["a", "b", "c", "d", "e"];
const run = (actions: TableAction[], from: TableState = INITIAL_TABLE_STATE) => actions.reduce(tableReducer, from);
const selected = (s: TableState) => [...s.selected].sort();

describe("moving the active row", () => {
  it("lands on the first row on the first press, whichever way it points", () => {
    expect(run([{ type: "move", delta: 1, ids }]).active).toBe(0);
    expect(run([{ type: "move", delta: -1, ids }]).active).toBe(0);
  });

  it("steps and stops at both ends", () => {
    const s = run([{ type: "activate", index: 3 }, { type: "move", delta: 1, ids }, { type: "move", delta: 1, ids }]);
    expect(s.active).toBe(4);
    expect(run([{ type: "activate", index: 1 }, { type: "move", delta: -1, ids }, { type: "move", delta: -1, ids }]).active).toBe(0);
  });

  it("jumps to the ends", () => {
    expect(run([{ type: "edge", to: "last", ids }]).active).toBe(4);
    expect(run([{ type: "activate", index: 3 }, { type: "edge", to: "first", ids }]).active).toBe(0);
  });

  it("does nothing on an empty list", () => {
    expect(run([{ type: "move", delta: 1, ids: [] }])).toBe(INITIAL_TABLE_STATE);
  });
});

describe("selecting with the keyboard", () => {
  it("x toggles the active row", () => {
    const on = run([{ type: "activate", index: 1 }, { type: "toggle", ids }]);
    expect(selected(on)).toEqual(["b"]);
    expect(selected(run([{ type: "toggle", ids }], on))).toEqual([]);
  });

  it("x with no active row selects nothing", () => {
    expect(selected(run([{ type: "toggle", ids }]))).toEqual([]);
  });

  it("Shift+x selects from the last toggled row to the active one, in either direction", () => {
    const down = run([{ type: "activate", index: 1 }, { type: "toggle", ids }, { type: "activate", index: 3 }, { type: "range", ids }]);
    expect(selected(down)).toEqual(["b", "c", "d"]);
    const up = run([{ type: "activate", index: 3 }, { type: "toggle", ids }, { type: "activate", index: 1 }, { type: "range", ids }]);
    expect(selected(up)).toEqual(["b", "c", "d"]);
  });

  it("Shift+x with no anchor selects just the active row", () => {
    expect(selected(run([{ type: "activate", index: 2 }, { type: "range", ids }]))).toEqual(["c"]);
  });

  it("a range adds to what was selected and moves the anchor", () => {
    const s = run([
      { type: "activate", index: 0 }, { type: "toggle", ids },
      { type: "activate", index: 2 }, { type: "toggle", ids },
      { type: "activate", index: 4 }, { type: "range", ids },
    ]);
    expect(selected(s)).toEqual(["a", "c", "d", "e"]);
    expect(s.anchor).toBe(4);
  });
});

describe("selecting with the pointer", () => {
  it("a click on a checkbox toggles that row and makes it active", () => {
    const s = run([{ type: "pick", index: 2, ids, shift: false }]);
    expect(selected(s)).toEqual(["c"]);
    expect(s.active).toBe(2);
  });

  it("a Shift click selects the range from the last click", () => {
    const s = run([{ type: "pick", index: 1, ids, shift: false }, { type: "pick", index: 4, ids, shift: true }]);
    expect(selected(s)).toEqual(["b", "c", "d", "e"]);
  });

  it("a Shift click with nothing clicked before is a plain click", () => {
    expect(selected(run([{ type: "pick", index: 3, ids, shift: true }]))).toEqual(["d"]);
  });
});

describe("select all, clear and prune", () => {
  it("the head checkbox selects every row, and a second press clears them", () => {
    const all = run([{ type: "all", ids }]);
    expect(selected(all)).toEqual(ids);
    expect(selected(run([{ type: "all", ids }], all))).toEqual([]);
  });

  it("selects the rest when only some were selected", () => {
    const some = run([{ type: "pick", index: 0, ids, shift: false }, { type: "all", ids }]);
    expect(selected(some)).toEqual(ids);
  });

  it("Esc clears the selection and keeps the active row", () => {
    const s = run([{ type: "activate", index: 2 }, { type: "toggle", ids }, { type: "clear" }]);
    expect(selected(s)).toEqual([]);
    expect(s.active).toBe(2);
    expect(s.anchor).toBeNull();
  });

  it("clearing an empty selection returns the same state, so nothing re-renders", () => {
    expect(run([{ type: "clear" }])).toBe(INITIAL_TABLE_STATE);
  });

  it("forgets selected rows that are no longer listed, and pulls the active row back in range", () => {
    const s = run([{ type: "all", ids }, { type: "activate", index: 4 }, { type: "prune", ids: ["a", "c"] }]);
    expect(selected(s)).toEqual(["a", "c"]);
    expect(s.active).toBe(1);
  });

  it("prune with nothing to forget keeps the same state", () => {
    const s = run([{ type: "toggle", ids }, { type: "activate", index: 0 }]);
    expect(tableReducer(s, { type: "prune", ids })).toBe(s);
  });

  it("does not change the state it was given", () => {
    const before = run([{ type: "pick", index: 0, ids, shift: false }]);
    const copy = [...before.selected];
    tableReducer(before, { type: "pick", index: 1, ids, shift: false });
    expect([...before.selected]).toEqual(copy);
  });
});

describe("tableKeyAction", () => {
  it("maps the movement keys", () => {
    expect(tableKeyAction({ key: "ArrowDown" })).toBe("next");
    expect(tableKeyAction({ key: "j" })).toBe("next");
    expect(tableKeyAction({ key: "ArrowUp" })).toBe("prev");
    expect(tableKeyAction({ key: "k" })).toBe("prev");
    expect(tableKeyAction({ key: "Home" })).toBe("first");
    expect(tableKeyAction({ key: "End" })).toBe("last");
  });

  it("maps open, select, range and clear", () => {
    expect(tableKeyAction({ key: "Enter" })).toBe("open");
    expect(tableKeyAction({ key: "x" })).toBe("toggle");
    expect(tableKeyAction({ key: "X", shiftKey: true })).toBe("range");
    expect(tableKeyAction({ key: "Escape" })).toBe("clear");
  });

  it("leaves chords and other keys to the browser", () => {
    expect(tableKeyAction({ key: "j", metaKey: true })).toBeNull();
    expect(tableKeyAction({ key: "x", ctrlKey: true })).toBeNull();
    expect(tableKeyAction({ key: "ArrowDown", altKey: true })).toBeNull();
    for (const key of ["a", " ", "Tab", "ArrowLeft", "/"]) expect(tableKeyAction({ key }), key).toBeNull();
  });
});

describe("targets", () => {
  it("text fields keep the keys typed into them", () => {
    for (const tagName of ["INPUT", "textarea", "Select"]) expect(isTypingTarget({ tagName }), tagName).toBe(true);
    expect(isTypingTarget({ tagName: "DIV", isContentEditable: true })).toBe(true);
    expect(isTypingTarget({ tagName: "TR" })).toBe(false);
    expect(isTypingTarget(null)).toBe(false);
  });

  it("a checkbox or button input is not a text field, so '/' reaches the search shortcut", () => {
    for (const type of ["checkbox", "radio", "button", "submit"]) {
      expect(isTypingTarget({ tagName: "INPUT", type }), type).toBe(false);
      expect(isInteractiveTarget({ tagName: "INPUT", type }), type).toBe(true);
    }
    for (const type of ["text", "search", "email", "", undefined]) expect(isTypingTarget({ tagName: "INPUT", type }), String(type)).toBe(true);
  });

  it("links and buttons keep Enter and x for themselves", () => {
    expect(isInteractiveTarget({ tagName: "A" })).toBe(true);
    expect(isInteractiveTarget({ tagName: "BUTTON" })).toBe(true);
    expect(isInteractiveTarget({ tagName: "INPUT" })).toBe(true);
    expect(isInteractiveTarget({ tagName: "TR" })).toBe(false);
  });
});

describe("sorting", () => {
  it("a new column starts ascending, the same column flips", () => {
    expect(nextSort(null, "name")).toEqual({ column: "name", direction: "asc" });
    expect(nextSort({ column: "name", direction: "asc" }, "name")).toEqual({ column: "name", direction: "desc" });
    expect(nextSort({ column: "name", direction: "desc" }, "name")).toEqual({ column: "name", direction: "asc" });
    expect(nextSort({ column: "name", direction: "desc" }, "age")).toEqual({ column: "age", direction: "asc" });
  });

  it("a column can start descending (numbers, dates)", () => {
    expect(nextSort(null, "findings", "desc")).toEqual({ column: "findings", direction: "desc" });
  });

  it("names the sort for assistive technology", () => {
    expect(ariaSort({ column: "a", direction: "asc" }, "a")).toBe("ascending");
    expect(ariaSort({ column: "a", direction: "desc" }, "a")).toBe("descending");
    expect(ariaSort({ column: "a", direction: "asc" }, "b")).toBe("none");
    expect(ariaSort(undefined, "a")).toBe("none");
  });
});

describe("pickCardColumns", () => {
  const cols = [
    { id: "name", priority: 2 },
    { id: "status", priority: 4 },
    { id: "owner", priority: 1 },
    { id: "sha", priority: 5, mono: true },
    { id: "when", priority: 3, mono: true },
    { id: "age", priority: 6, mono: true, cards: "hide" as const },
  ];

  it("takes the two highest priorities as the two lines", () => {
    const { primary, secondary } = pickCardColumns(cols);
    expect(primary?.id).toBe("owner");
    expect(secondary?.id).toBe("name");
  });

  it("makes the meta line from the remaining mono columns in column order, leaving out hidden ones", () => {
    expect(pickCardColumns(cols).meta.map((c) => c.id)).toEqual(["sha", "when"]);
  });

  it("defaults the priority to the column's position", () => {
    const { primary, secondary, meta } = pickCardColumns([{ id: "a" }, { id: "b" }, { id: "c", mono: true }]);
    expect([primary?.id, secondary?.id, meta.map((c) => c.id)]).toEqual(["a", "b", ["c"]]);
  });

  it("copes with one column and with none", () => {
    expect(pickCardColumns([{ id: "a" }]).secondary).toBeUndefined();
    expect(pickCardColumns([]).primary).toBeUndefined();
  });
});

describe("groupRows", () => {
  it("gathers rows under their key, in first-seen order", () => {
    const rows = [{ g: "x", n: 1 }, { g: "y", n: 2 }, { g: "x", n: 3 }];
    expect(groupRows(rows, (r) => r.g)).toEqual([
      { key: "x", rows: [rows[0], rows[2]] },
      { key: "y", rows: [rows[1]] },
    ]);
  });
});

describe("skeletonVisible", () => {
  it("shows the skeleton only once loading has lasted the delay", () => {
    expect(skeletonVisible(true, 999, 1000)).toBe(false);
    expect(skeletonVisible(true, 1000, 1000)).toBe(true);
    expect(skeletonVisible(false, 5000, 1000)).toBe(false);
    expect(skeletonVisible(true, 0, 0)).toBe(true);
  });
});

describe("rovingIndex", () => {
  it("keeps exactly one row in the tab order", () => {
    expect(rovingIndex(-1, 5)).toBe(0);
    expect(rovingIndex(2, 5)).toBe(2);
    // active was row 4, then a group collapsed and only 3 rows remain
    expect(rovingIndex(4, 3)).toBe(2);
    expect(rovingIndex(0, 0)).toBe(0);
  });
});
