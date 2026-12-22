/**
 * The text version of the knowledge-base links graph (`KbGraphView` in
 * `./knowledge-base.tsx`), and the shape each status is drawn with.
 *
 * The graph is a picture: a keyboard can step through its nodes, but a screen
 * reader is better served by a list that says the same thing in words, every
 * note with its status and the notes it links to and from. Pure, so it is
 * tested without a DOM.
 */

import type { KbGraph } from "@/lib/api";

/** A status is drawn with a shape as well as a colour, so it is not told by
 *  colour alone: verified a circle, needs review a triangle, draft a square. */
export type NodeShape = "circle" | "triangle" | "square";

export function shapeOf(status: string | undefined): NodeShape {
  if (status === "needs-review") return "triangle";
  if (status === "draft") return "square";
  return "circle";
}

export type GraphListLink = {
  /** "out": this note links to `path`; "back": `path` links to this note. */
  dir: "out" | "back";
  kind: string;
  path: string;
  title: string;
  /** A note of another repository: it is named, not opened. */
  external: boolean;
  repo?: string;
};

export type GraphListRow = {
  path: string;
  title: string;
  status?: string;
  card: boolean;
  external: boolean;
  repo?: string;
  links: GraphListLink[];
};

/** One row per drawn note, in the graph's order, with its links out and in.
 *  An edge to a note that is not drawn is left out, as the picture leaves it. */
export function graphRows(graph: KbGraph): GraphListRow[] {
  const byPath = new Map(graph.nodes.map((n) => [n.path, n]));
  const links = new Map<string, GraphListLink[]>(graph.nodes.map((n) => [n.path, []]));
  for (const e of graph.edges) {
    const a = byPath.get(e.source);
    const b = byPath.get(e.target);
    if (!a || !b) continue;
    links.get(a.path)!.push({ dir: "out", kind: e.kind, path: b.path, title: b.title, external: !!b.external, repo: b.repo });
    links.get(b.path)!.push({ dir: "back", kind: e.kind, path: a.path, title: a.title, external: !!a.external, repo: a.repo });
  }
  return graph.nodes.map((n) => ({
    path: n.path,
    title: n.title,
    status: n.card ? n.status : undefined,
    card: n.card,
    external: !!n.external,
    repo: n.repo,
    links: links.get(n.path) ?? [],
  }));
}
