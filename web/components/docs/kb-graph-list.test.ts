import { describe, expect, it } from "vitest";

import type { KbGraph } from "@/lib/api";
import { graphRows, shapeOf } from "./kb-graph-list";

const graph: KbGraph = {
  nodes: [
    { path: "kb/a.md", title: "A", type: "process", card: true, status: "verified" },
    { path: "kb/b.md", title: "B", type: "process", card: true, status: "draft" },
    { path: "mod/c.md", title: "C", type: "module", card: false, status: "draft" },
    { path: "other:kb/d.md", title: "D", type: "process", card: true, external: true, repo: "other" },
  ],
  edges: [
    { source: "kb/a.md", target: "kb/b.md", kind: "related" },
    { source: "kb/b.md", target: "mod/c.md", kind: "ref" },
    { source: "kb/a.md", target: "other:kb/d.md", kind: "link" },
    { source: "kb/a.md", target: "kb/missing.md", kind: "link" },
  ],
  dangling: {}, omitted: 0,
};

describe("graphRows", () => {
  const rows = graphRows(graph);

  it("lists every drawn note once, in the graph's order", () => {
    expect(rows.map((r) => r.path)).toEqual(["kb/a.md", "kb/b.md", "mod/c.md", "other:kb/d.md"]);
  });

  it("gives each note its links out and in, with the other note's title", () => {
    expect(rows[0].links).toEqual([
      { dir: "out", kind: "related", path: "kb/b.md", title: "B", external: false, repo: undefined },
      { dir: "out", kind: "link", path: "other:kb/d.md", title: "D", external: true, repo: "other" },
    ]);
    expect(rows[1].links.map((l) => [l.dir, l.path])).toEqual([["back", "kb/a.md"], ["out", "mod/c.md"]]);
    expect(rows[3].links).toEqual([
      { dir: "back", kind: "link", path: "kb/a.md", title: "A", external: false, repo: undefined },
    ]);
  });

  it("leaves out an edge to a note that is not drawn", () => {
    expect(rows[0].links.some((l) => l.path === "kb/missing.md")).toBe(false);
  });

  it("names a status only for a card: a generated note has none", () => {
    expect(rows.map((r) => r.status)).toEqual(["verified", "draft", undefined, undefined]);
    expect(rows[3].external).toBe(true);
  });
});

describe("shapeOf", () => {
  it("draws each status with its own shape, so colour is not the only cue", () => {
    const shapes = ["verified", "needs-review", "draft"].map(shapeOf);
    expect(new Set(shapes).size).toBe(3);
    expect(shapeOf("verified")).toBe("circle");
    expect(shapeOf("needs-review")).toBe("triangle");
    expect(shapeOf("draft")).toBe("square");
  });

  it("falls back to a circle for a status it does not know", () => {
    expect(shapeOf(undefined)).toBe("circle");
    expect(shapeOf("archived")).toBe("circle");
  });
});
