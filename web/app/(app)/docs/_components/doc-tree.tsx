"use client";

// Page-local: no shared component for this yet.
//
// The notes of a repository as folders and notes. Folders open and close with
// a button that says so (aria-expanded); a note is a button too, and the open
// one is marked with aria-current. Tab walks it in reading order. It is a
// list of disclosures, not an ARIA tree, so nothing here needs arrow-key
// handling to be reachable.

import { ChevronRightIcon, FileTextIcon, FolderIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import { StatusBadge } from "@/components/docs/knowledge-base";
import type { TreeNode } from "@/components/docs/doc-tree";

export type DocTreeNote = { path: string; title: string; type?: string; status?: string; card?: boolean };

export function DocTree({
  nodes,
  open,
  onToggle,
  current,
  onPick,
  depth = 0,
}: {
  nodes: readonly TreeNode<DocTreeNote>[];
  open: ReadonlySet<string>;
  onToggle: (folder: string) => void;
  current: string | null;
  onPick: (path: string) => void;
  depth?: number;
}) {
  return (
    <ul role="list" className={cn("m-0 list-none space-y-0.5 p-0", depth > 0 && "ml-3 border-l border-[var(--color-border)] pl-1.5")}>
      {nodes.map((node) =>
        node.kind === "folder" ? (
          <li key={`f:${node.path}`}>
            <button
              type="button"
              aria-expanded={open.has(node.path)}
              onClick={() => onToggle(node.path)}
              className="flex min-h-9 w-full items-center gap-1.5 rounded-md px-2 py-1 text-left text-dense hover:bg-[var(--color-accent)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] md:min-h-8"
            >
              <ChevronRightIcon aria-hidden className={cn("size-3.5 shrink-0 text-[var(--color-muted-foreground)] transition-transform", open.has(node.path) && "rotate-90")} />
              <FolderIcon aria-hidden className="size-3.5 shrink-0 text-[var(--color-muted-foreground)]" />
              <span className="min-w-0 flex-1 truncate font-medium">{node.name}</span>
              <span className="text-xs tabular-nums text-[var(--color-muted-foreground)]">{node.count}</span>
            </button>
            {open.has(node.path) && (
              <DocTree nodes={node.children} open={open} onToggle={onToggle} current={current} onPick={onPick} depth={depth + 1} />
            )}
          </li>
        ) : (
          <li key={`n:${node.path}`}>
            <NoteButton note={node.note} current={current} onPick={onPick} />
          </li>
        ),
      )}
    </ul>
  );
}

export function NoteButton({
  note, current, onPick,
}: { note: DocTreeNote; current: string | null; onPick: (path: string) => void }) {
  const active = current === note.path;
  return (
    <button
      type="button"
      onClick={() => onPick(note.path)}
      aria-current={active ? "true" : undefined}
      title={note.type ? `${note.path} · ${note.type}` : note.path}
      className={cn(
        "flex min-h-9 w-full items-center gap-1.5 rounded-md px-2 py-1 text-left text-dense hover:bg-[var(--color-accent)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] md:min-h-8",
        active && "bg-[var(--color-selected)] font-medium",
      )}
    >
      <FileTextIcon aria-hidden className="size-3.5 shrink-0 text-[var(--color-muted-foreground)]" />
      <span className="min-w-0 flex-1 truncate">{note.title || note.path}</span>
      {note.card && <StatusBadge status={note.status} />}
    </button>
  );
}
