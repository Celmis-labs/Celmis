/**
 * Sources of one answer, as the sources rail lists them.
 *
 * An answer cites files in its text as inline code (`api/refunds.py:13`) and
 * the server reports what it read (`files_read`) and which documentation notes
 * it matched (`vault_hits`). The rail shows all three kinds as one numbered
 * list, the files the text cites first, so every citation in the text has an
 * entry here and a click on it goes to the file.
 */

import type { MessageMeta } from "@/lib/api";

export type SourceKind = "code" | "doc";

export interface SourceEntry {
  /** Stable within one answer: kind, path and line. */
  id: string;
  /** 1-based position in the list. */
  n: number;
  kind: SourceKind;
  path: string;
  /** "13" or "13-40"; null when the whole file is meant. */
  line: string | null;
  repo: string | null;
  /** True when the answer's text names this file. */
  cited: boolean;
}

const CODE_EXT = "ts|tsx|py|go|rs|js|jsx|md|json|yml|yaml|sql|css|java|kt|cs|rb|php|c|h|cpp|swift|vue|svelte|sh|bsl";
const CITE_IN_TEXT = new RegExp(
  "`([\\w./@-]+\\.(?:" + CODE_EXT + "))(?:(?:#L|:)(\\d+(?:-\\d+)?))?`",
  "g",
);

/** Files named as inline code in an answer, in the order they first appear. */
export function extractCitations(text: string): Array<{ path: string; line: string | null }> {
  const seen = new Set<string>();
  const out: Array<{ path: string; line: string | null }> = [];
  for (const m of text.matchAll(CITE_IN_TEXT)) {
    const path = m[1];
    const line = m[2] ?? null;
    const key = `${path}:${line ?? ""}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({ path, line });
  }
  return out;
}

const sameFile = (a: string, b: string) => a === b || a.endsWith(`/${b}`) || b.endsWith(`/${a}`);

export function buildSources(text: string, meta: MessageMeta | null): SourceEntry[] {
  const list: Omit<SourceEntry, "n">[] = [];
  for (const c of extractCitations(text)) {
    list.push({
      id: `code:${c.path}:${c.line ?? ""}`,
      kind: "code", path: c.path, line: c.line, repo: null, cited: true,
    });
  }
  for (const p of meta?.files_read ?? []) {
    if (list.some((e) => e.kind === "code" && sameFile(e.path, p))) continue;
    list.push({ id: `code:${p}:`, kind: "code", path: p, line: null, repo: null, cited: false });
  }
  for (const h of meta?.vault_hits ?? []) {
    const id = `doc:${h.repo ?? ""}/${h.note_path}`;
    if (list.some((e) => e.id === id)) continue;
    list.push({ id, kind: "doc", path: h.note_path, line: null, repo: h.repo ?? null, cited: false });
  }
  return list.map((e, i) => ({ ...e, n: i + 1 }));
}

/** Where a source opens: the search page resolves a file name to the file. */
export function sourceHref(e: Pick<SourceEntry, "path">): string {
  const base = e.path.split("/").pop() ?? e.path;
  return `/search?q=${encodeURIComponent(base.replace(/\.md$/, ""))}`;
}
