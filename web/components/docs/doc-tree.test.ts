import { describe, expect, it } from "vitest";

import {
  ancestorFolders, buildTree, countNotes, filterNotes, initialOpenFolders, pickRepo, stillGenerating,
  type TreeNode,
} from "./doc-tree";

const note = (path: string, title = path) => ({ path, title });
const names = (nodes: TreeNode<{ path: string; title: string }>[]) => nodes.map((n) => `${n.kind}:${n.name}`);

describe("buildTree", () => {
  it("puts folders first and sorts notes by title", () => {
    const tree = buildTree([
      note("web/page.md", "Page"), note("api/auth/login.md", "Login"), note("api/users.md", "Users"),
      note("README.md", "Readme"), note("api/auth/token.md", "Token"),
    ]);
    expect(names(tree)).toEqual(["folder:api", "folder:web", "note:Readme"]);
    const api = tree[0] as Extract<TreeNode<{ path: string; title: string }>, { kind: "folder" }>;
    expect(names(api.children)).toEqual(["folder:auth", "note:Users"]);
    expect(api.count).toBe(3);
  });

  it("does not draw a folder that holds everything", () => {
    const tree = buildTree([note("modules/a.md", "A"), note("modules/b.md", "B")]);
    expect(names(tree)).toEqual(["note:A", "note:B"]);
  });

  it("keeps a folder that has company", () => {
    const tree = buildTree([note("modules/a.md", "A"), note("index.md", "Index")]);
    expect(names(tree)).toEqual(["folder:modules", "note:Index"]);
  });

  it("copes with no notes", () => {
    expect(buildTree([])).toEqual([]);
    expect(countNotes(buildTree([]))).toBe(0);
  });
});

describe("folders", () => {
  it("names the folders above a note", () => {
    expect(ancestorFolders("a/b/c.md")).toEqual(["a", "a/b"]);
    expect(ancestorFolders("c.md")).toEqual([]);
  });

  it("opens everything in a small tree and only the way to the open note in a big one", () => {
    const small = buildTree([note("a/x.md"), note("b/y.md")]);
    expect([...initialOpenFolders(small, 2, null)].sort()).toEqual(["a", "b"]);
    const big = buildTree([note("a/x.md"), note("b/c/y.md")]);
    expect([...initialOpenFolders(big, 500, "b/c/y.md")].sort()).toEqual(["b", "b/c"]);
  });
});

describe("filterNotes", () => {
  it("needs every word, in the title or the path", () => {
    const notes = [note("api/auth.md", "Authentication"), note("web/auth.md", "Sign in")];
    expect(filterNotes(notes, "auth api").map((n) => n.path)).toEqual(["api/auth.md"]);
    expect(filterNotes(notes, "  ")).toHaveLength(2);
    expect(filterNotes(notes, "zzz")).toEqual([]);
  });
});

describe("stillGenerating", () => {
  const base = { startedAt: 0, lastChangeAt: 0, now: 0, count: 0 };
  it("waits while nothing exists yet", () => {
    expect(stillGenerating({ ...base, now: 600_000 })).toBe(true);
  });
  it("stops 90 seconds after the last new note", () => {
    expect(stillGenerating({ ...base, count: 5, lastChangeAt: 100_000, now: 150_000 })).toBe(true);
    expect(stillGenerating({ ...base, count: 5, lastChangeAt: 100_000, now: 191_000 })).toBe(false);
  });
  it("gives up after fifteen minutes whatever happens", () => {
    expect(stillGenerating({ ...base, now: 15 * 60_000 + 1 })).toBe(false);
  });
});

describe("pickRepo", () => {
  it("prefers the link, then the last one used, then the first", () => {
    const slugs = ["a", "b", "c"];
    expect(pickRepo(slugs, "c", "b")).toBe("c");
    expect(pickRepo(slugs, "zz", "b")).toBe("b");
    expect(pickRepo(slugs, null, "gone")).toBe("a");
    expect(pickRepo([], "a", "b")).toBe("");
  });
});
