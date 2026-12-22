/**
 * The pure half of the documentation reader: the notes of a repository as a
 * tree of folders, the filter over it, and the rule that decides when a
 * generation that was started is no longer worth waiting for. No imports, so
 * vitest runs it on its own.
 */

export type TreeNote = { path: string; title: string };

export type TreeNode<T extends TreeNote> =
  | { kind: "folder"; name: string; path: string; count: number; children: TreeNode<T>[] }
  | { kind: "note"; name: string; path: string; note: T };

const byName = (a: string, b: string) => a.localeCompare(b, undefined, { sensitivity: "base", numeric: true });

/** The notes as a tree: folders first, each folder's notes by title. A folder
 *  that is the only thing at its level (`modules/` holding everything) is not
 *  drawn: it would be one more click to the same list. */
export function buildTree<T extends TreeNote>(notes: readonly T[]): TreeNode<T>[] {
  type Draft = { name: string; path: string; folders: Map<string, Draft>; notes: T[] };
  const root: Draft = { name: "", path: "", folders: new Map(), notes: [] };
  for (const note of notes) {
    const parts = note.path.split("/").filter(Boolean);
    let at = root;
    for (const part of parts.slice(0, -1)) {
      const path = at.path ? `${at.path}/${part}` : part;
      let next = at.folders.get(part);
      if (!next) {
        next = { name: part, path, folders: new Map(), notes: [] };
        at.folders.set(part, next);
      }
      at = next;
    }
    at.notes.push(note);
  }
  const finish = (d: Draft): TreeNode<T>[] => {
    const folders = [...d.folders.values()]
      .sort((a, b) => byName(a.name, b.name))
      .map((f): TreeNode<T> => {
        const children = finish(f);
        return { kind: "folder", name: f.name, path: f.path, count: countNotes(children), children };
      });
    const leaves = [...d.notes]
      .sort((a, b) => byName(a.title || a.path, b.title || b.path))
      .map((note): TreeNode<T> => ({ kind: "note", name: note.title || note.path, path: note.path, note }));
    return [...folders, ...leaves];
  };
  let top = finish(root);
  while (top.length === 1 && top[0].kind === "folder") top = top[0].children;
  return top;
}

export function countNotes<T extends TreeNote>(nodes: readonly TreeNode<T>[]): number {
  return nodes.reduce((n, node) => n + (node.kind === "note" ? 1 : node.count), 0);
}

/** `a/b/c.md` → `["a", "a/b"]`: the folders that must be open to show it. */
export function ancestorFolders(path: string): string[] {
  const parts = path.split("/").filter(Boolean).slice(0, -1);
  return parts.map((_, i) => parts.slice(0, i + 1).join("/"));
}

/** Every folder path in the tree. */
export function folderPaths<T extends TreeNote>(nodes: readonly TreeNode<T>[]): string[] {
  return nodes.flatMap((n) => (n.kind === "folder" ? [n.path, ...folderPaths(n.children)] : []));
}

/** Folders open when a repository's tree is first shown: all of them while the
 *  tree is small enough to read at a glance, none above that, and always the
 *  ones that lead to the note that is open. */
export function initialOpenFolders<T extends TreeNote>(
  tree: readonly TreeNode<T>[],
  total: number,
  openNote: string | null,
): Set<string> {
  const open = new Set(total <= 60 ? folderPaths(tree) : []);
  if (openNote) ancestorFolders(openNote).forEach((p) => open.add(p));
  return open;
}

/** The notes whose title or path contains every word of the filter. */
export function filterNotes<T extends TreeNote>(notes: readonly T[], filter: string): T[] {
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return [...notes];
  return notes.filter((n) => {
    const hay = `${n.title} ${n.path}`.toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

export const GENERATION_WINDOW_MS = 15 * 60_000;
export const GENERATION_QUIET_MS = 90_000;

/** Whether a generation that was started should still be shown as running.
 *  The server reports no progress for it, so this goes by what is visible: it
 *  is over after 15 minutes, or when notes exist and none has appeared for 90
 *  seconds. */
export function stillGenerating(s: { startedAt: number; lastChangeAt: number; now: number; count: number }): boolean {
  if (s.now - s.startedAt > GENERATION_WINDOW_MS) return false;
  if (s.count > 0 && s.now - s.lastChangeAt > GENERATION_QUIET_MS) return false;
  return true;
}

/** The repository to show first: the one named in the link, else the last one
 *  used if it still exists, else the first. "" when there are none. */
export function pickRepo(slugs: readonly string[], named: string | null, remembered: string | null): string {
  if (named && slugs.includes(named)) return named;
  if (remembered && slugs.includes(remembered)) return remembered;
  return slugs[0] ?? "";
}
