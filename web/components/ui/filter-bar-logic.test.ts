import { describe, expect, it } from "vitest";

import { activeChips, isSearchShortcut, splitFilters } from "@/components/ui/filter-bar-logic";

describe("isSearchShortcut", () => {
  it("is / pressed on the page", () => {
    expect(isSearchShortcut({ key: "/", target: { tagName: "BODY" } })).toBe(true);
    expect(isSearchShortcut({ key: "/" })).toBe(true);
  });

  it("is / pressed on a checkbox, which is not a text field", () => {
    expect(isSearchShortcut({ key: "/", target: { tagName: "INPUT", type: "checkbox" } })).toBe(true);
    expect(isSearchShortcut({ key: "/", target: { tagName: "INPUT", type: "text" } })).toBe(false);
  });

  it("is not / typed into a field", () => {
    expect(isSearchShortcut({ key: "/", target: { tagName: "INPUT" } })).toBe(false);
    expect(isSearchShortcut({ key: "/", target: { tagName: "TEXTAREA" } })).toBe(false);
    expect(isSearchShortcut({ key: "/", target: { tagName: "DIV", isContentEditable: true } })).toBe(false);
  });

  it("is not a chord, another key or a key somebody handled", () => {
    expect(isSearchShortcut({ key: "/", metaKey: true })).toBe(false);
    expect(isSearchShortcut({ key: "/", ctrlKey: true })).toBe(false);
    expect(isSearchShortcut({ key: "s" })).toBe(false);
    expect(isSearchShortcut({ key: "/", defaultPrevented: true })).toBe(false);
  });
});

const status = { id: "status", label: "Status", value: "failed", options: [{ value: "failed", label: "Failed" }, { value: "ok", label: "Passed" }] };
const repo = { id: "repo", label: "Repository", value: "", options: [{ value: "a/b", label: "a/b" }] };
const branch = { id: "branch", label: "Branch", value: "gone", options: [{ value: "main", label: "main" }] };

describe("activeChips", () => {
  it("makes a chip for each filter that is set, in order, with the option's label", () => {
    expect(activeChips([status, repo, branch])).toEqual([
      { id: "status", filterLabel: "Status", valueLabel: "Failed" },
      { id: "branch", filterLabel: "Branch", valueLabel: "gone" },
    ]);
  });

  it("makes none when nothing is set", () => {
    expect(activeChips([repo])).toEqual([]);
  });
});

describe("splitFilters", () => {
  const list = [1, 2, 3, 4, 5, 6];

  it("shows four and folds the rest", () => {
    expect(splitFilters(list)).toEqual({ shown: [1, 2, 3, 4], more: [5, 6] });
  });

  it("folds nothing when there are four or fewer", () => {
    expect(splitFilters([1, 2, 3, 4]).more).toEqual([]);
    expect(splitFilters([]).shown).toEqual([]);
  });

  it("takes another limit", () => {
    expect(splitFilters(list, 2).more).toHaveLength(4);
  });
});
