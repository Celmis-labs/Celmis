"use client";

/**
 * A unified diff, read-only: a list of the changed files, the hunks of the
 * file that is open, two columns of line numbers, and a mark on every line a
 * finding points at. Plain monospace, no syntax colour — what changed is the
 * only thing it has to say.
 *
 * Only the open file is rendered (lazy per file), and a very long file shows
 * its first lines with a button for the rest, so a 40-file diff costs one
 * file's worth of DOM. The loading, error and empty states are part of the
 * component, because a diff is fetched on demand and each of them is real.
 *
 * `parseUnifiedDiff` is a plain function so the parsing is tested on its own.
 */

import { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  AlertTriangleIcon, FileDiffIcon, FileMinusIcon, FilePlusIcon, FileSymlinkIcon,
  FileTextIcon,
} from "lucide-react";

import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { SeverityIcon, type Severity } from "@/components/ui/status";

/** The mark's colour comes from its own severity, as the badges do. */
const MARK_TEXT: Record<Severity, string> = {
  critical: "text-[var(--color-sev-critical)]",
  error: "text-[var(--color-sev-error)]",
  warning: "text-[var(--color-sev-warning)]",
  info: "text-[var(--color-sev-info)]",
};
const MARK_EDGE: Record<Severity, string> = {
  critical: "border-l-[var(--color-sev-critical)]",
  error: "border-l-[var(--color-sev-error)]",
  warning: "border-l-[var(--color-sev-warning)]",
  info: "border-l-[var(--color-sev-info)]",
};
const MARK_SOFT: Record<Severity, string> = {
  critical: "bg-[var(--color-sev-critical-soft)] text-[var(--color-sev-critical)]",
  error: "bg-[var(--color-sev-error-soft)] text-[var(--color-sev-error)]",
  warning: "bg-[var(--color-sev-warning-soft)] text-[var(--color-sev-warning)]",
  info: "bg-[var(--color-sev-info-soft)] text-[var(--color-sev-info)]",
};
const RANK: Record<Severity, number> = { critical: 0, error: 1, warning: 2, info: 3 };
/** The most severe of a list of marks. */
function worst(ms: DiffMark[]): Severity {
  return ms.reduce<Severity>((w, m) => (RANK[m.severity] < RANK[w] ? m.severity : w), "info");
}

// ─── parsing ────────────────────────────────────────────────────────────

export type DiffLineKind = "add" | "del" | "ctx";
export type DiffLine = {
  kind: DiffLineKind;
  /** Line number in the old file; null for an added line. */
  oldNo: number | null;
  /** Line number in the new file; null for a removed line. */
  newNo: number | null;
  text: string;
};
export type DiffHunk = { header: string; lines: DiffLine[] };
export type DiffFileStatus = "added" | "deleted" | "renamed" | "modified";
export type DiffFile = {
  path: string;
  oldPath: string | null;
  status: DiffFileStatus;
  binary: boolean;
  added: number;
  removed: number;
  hunks: DiffHunk[];
};

const HUNK = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/;

function stripPrefix(p: string, prefix: "a/" | "b/"): string {
  const t = p.trim().replace(/\t.*$/, "");
  return t.startsWith(prefix) ? t.slice(2) : t;
}

/** Splits `a/x b/y` of a `diff --git` line. Paths with spaces are ambiguous
 *  in that line, so when both halves are equal-length mirrors it is cut in
 *  the middle; the `---` / `+++` lines settle the names afterwards anyway. */
function gitHeaderPaths(rest: string): [string, string] {
  const m = rest.match(/^a\/(.+) b\/(.+)$/);
  if (m) return [m[1], m[2]];
  const half = Math.floor((rest.length - 1) / 2);
  return [stripPrefix(rest.slice(0, half), "a/"), stripPrefix(rest.slice(half + 1), "b/")];
}

export function parseUnifiedDiff(text: string): DiffFile[] {
  const files: DiffFile[] = [];
  if (!text) return files;
  const lines = text.split("\n");
  let cur: DiffFile | null = null;
  let hunk: DiffHunk | null = null;
  let oldNo = 0;
  let newNo = 0;
  let oldLeft = 0;
  let newLeft = 0;

  const start = (path: string, oldPath: string | null): DiffFile => {
    const f: DiffFile = {
      path, oldPath, status: "modified", binary: false, added: 0, removed: 0, hunks: [],
    };
    files.push(f);
    hunk = null;
    oldLeft = 0;
    newLeft = 0;
    return f;
  };

  for (let i = 0; i < lines.length; i++) {
    const ln = lines[i];
    const inHunk = hunk !== null && (oldLeft > 0 || newLeft > 0);

    if (inHunk && cur && hunk) {
      const h: DiffHunk = hunk;
      const c = ln[0];
      // A new file header always ends the hunk, whatever the counts said
      // (a truncated or hand-edited diff).
      if (!ln.startsWith("diff --git ")) {
        if (c === "\\") continue; // "\ No newline at end of file"
        if (c === "+") {
          h.lines.push({ kind: "add", oldNo: null, newNo: newNo++, text: ln.slice(1) });
          newLeft--;
          cur.added++;
          continue;
        }
        if (c === "-") {
          h.lines.push({ kind: "del", oldNo: oldNo++, newNo: null, text: ln.slice(1) });
          oldLeft--;
          cur.removed++;
          continue;
        }
        if (c === " " || ln === "") {
          h.lines.push({ kind: "ctx", oldNo: oldNo++, newNo: newNo++, text: ln.slice(1) });
          oldLeft--;
          newLeft--;
          continue;
        }
      }
      oldLeft = 0;
      newLeft = 0;
    }

    if (ln.startsWith("diff --git ")) {
      const [a, b] = gitHeaderPaths(ln.slice("diff --git ".length));
      cur = start(b, a === b ? null : a);
      continue;
    }
    if (ln.startsWith("--- ") && lines[i + 1]?.startsWith("+++ ")) {
      const oldP = ln.slice(4).trim();
      const newP = lines[i + 1].slice(4).trim();
      // A plain `diff -u` has no `diff --git` line: the pair starts the file.
      if (!cur || cur.hunks.length > 0) cur = start("", null);
      if (oldP === "/dev/null") cur.status = "added";
      else cur.oldPath = stripPrefix(oldP, "a/");
      if (newP === "/dev/null") {
        cur.status = "deleted";
        cur.path = cur.path || stripPrefix(oldP, "a/");
      } else {
        cur.path = stripPrefix(newP, "b/");
      }
      i++;
      continue;
    }
    if (!cur) continue;
    if (ln.startsWith("new file mode")) cur.status = "added";
    else if (ln.startsWith("deleted file mode")) cur.status = "deleted";
    else if (ln.startsWith("rename from ")) {
      cur.status = "renamed";
      cur.oldPath = ln.slice("rename from ".length).trim();
    } else if (ln.startsWith("rename to ")) {
      cur.path = ln.slice("rename to ".length).trim();
    } else if (ln.startsWith("Binary files ") || ln.startsWith("GIT binary patch")) {
      cur.binary = true;
    } else {
      const m = ln.match(HUNK);
      if (m) {
        hunk = { header: ln, lines: [] };
        cur.hunks.push(hunk);
        oldNo = parseInt(m[1], 10);
        newNo = parseInt(m[3], 10);
        oldLeft = m[2] === undefined ? 1 : parseInt(m[2], 10);
        newLeft = m[4] === undefined ? 1 : parseInt(m[4], 10);
      }
    }
  }
  return files.filter((f) => f.path !== "");
}

function normPath(p: string): string {
  return p.replace(/^\.?\/+/, "");
}

// ─── the component ──────────────────────────────────────────────────────

/** A line a finding points at, in the NEW file. */
export type DiffMark = {
  id: string;
  file: string;
  line: number;
  severity: Severity;
  label: string;
};

/** Show only the lines around one line of one file, with no file list: the
 *  excerpt a finding card carries. */
export type DiffExcerpt = { path: string; line: number; context?: number };

const FIRST_LINES = 400;

/** Arrow keys, Home and End move between the buttons of a list (the file
 *  list), so 40 files are not 40 Tab presses to walk through. */
export function listKeyTarget(key: string, at: number, count: number): number | null {
  if (count === 0) return null;
  if (key === "ArrowDown") return Math.min(count - 1, at + 1);
  if (key === "ArrowUp") return Math.max(0, at - 1);
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  return null;
}

/** `n` and `p` inside the diff move to the next and previous hunk. `at` is
 *  the hunk that has focus, -1 when none does. */
export function hunkKeyTarget(key: string, at: number, count: number): number | null {
  if (count === 0) return null;
  if (key === "n") return Math.min(count - 1, at + 1);
  if (key === "p") return at < 0 ? 0 : Math.max(0, at - 1);
  return null;
}

function FileStatusIcon({ file }: { file: DiffFile }) {
  const cls = "size-4 shrink-0 text-[var(--color-muted-foreground)]";
  if (file.status === "added") return <FilePlusIcon aria-hidden className={cls} />;
  if (file.status === "deleted") return <FileMinusIcon aria-hidden className={cls} />;
  if (file.status === "renamed") return <FileSymlinkIcon aria-hidden className={cls} />;
  return <FileTextIcon aria-hidden className={cls} />;
}

/** The hunks to draw: around one line when asked, and never more than `limit`
 *  lines in all (the rest is counted, not drawn). */
function windowHunks(
  hunks: DiffHunk[],
  around: { line: number; context: number } | null,
  limit: number,
): { hunks: DiffHunk[]; hidden: number } {
  let budget = limit;
  let hidden = 0;
  const out: DiffHunk[] = [];
  for (const h of hunks) {
    let ls = h.lines;
    if (around) {
      const at = ls.findIndex((l) => l.newNo === around.line);
      ls = at < 0 ? [] : ls.slice(Math.max(0, at - around.context), at + around.context + 1);
    }
    if (ls.length > budget) {
      hidden += ls.length - budget;
      ls = ls.slice(0, budget);
    }
    budget -= ls.length;
    if (ls.length > 0) out.push({ header: h.header, lines: ls });
  }
  return { hunks: out, hidden };
}

export function DiffViewer({
  diff,
  loading = false,
  error = null,
  onRetry,
  available = true,
  marks = [],
  activePath,
  onActivePathChange,
  focusLine = null,
  onSelectMark,
  excerpt,
  className,
}: {
  /** The unified diff text. */
  diff: string | null | undefined;
  loading?: boolean;
  /** The reason it could not be fetched; shows the error state. */
  error?: string | null;
  onRetry?: () => void;
  /** False when the server holds no diff for this run. */
  available?: boolean;
  marks?: DiffMark[];
  /** The open file; uncontrolled (first file with a mark, else first) when absent. */
  activePath?: string | null;
  onActivePathChange?: (path: string) => void;
  /** A line of the open file to scroll to and outline. */
  focusLine?: number | null;
  /** Makes the mark on a line a button. */
  onSelectMark?: (mark: DiffMark) => void;
  excerpt?: DiffExcerpt;
  className?: string;
}) {
  const t = useT();
  const files = useMemo(() => (diff ? parseUnifiedDiff(diff) : []), [diff]);
  const marksByFile = useMemo(() => {
    const m = new Map<string, DiffMark[]>();
    for (const mk of marks) {
      const k = normPath(mk.file);
      m.set(k, [...(m.get(k) ?? []), mk]);
    }
    return m;
  }, [marks]);
  const [picked, setPicked] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const keysHintId = useId();

  const wanted = excerpt?.path ?? activePath ?? picked;
  const defaultFile = files.find((f) => marksByFile.has(normPath(f.path))) ?? files[0];
  const wantedFile = wanted != null
    ? files.find((f) => normPath(f.path) === normPath(wanted))
    : undefined;
  // An excerpt names one file; if that file is not in the diff there is
  // nothing to show, and another file's lines must not stand in for it.
  const fileMissing = excerpt != null && wantedFile == null;
  const current = excerpt ? wantedFile : (wantedFile ?? defaultFile);

  const focusAt = excerpt?.line ?? focusLine;
  useEffect(() => {
    if (focusAt == null) return;
    const el = bodyRef.current?.querySelector<HTMLElement>(`[data-new-line="${focusAt}"]`);
    el?.scrollIntoView({ block: "nearest", inline: "nearest" });
    // "View in Changes" lands keyboard and screen-reader users on the line
    // too, not only the eye; an excerpt in a card never takes the focus.
    if (!excerpt && focusLine != null) el?.focus({ preventScroll: true });
  }, [focusAt, current?.path, expanded, excerpt, focusLine]);

  if (loading) {
    return (
      <div role="status" aria-busy="true" aria-label={t("reviews.diff.loading")}
        className={cn("space-y-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-4", className)}>
        <Skeleton className="h-4 w-1/3" />
        {Array.from({ length: 8 }).map((_, i) => (
          <Skeleton key={i} className="h-3.5" style={{ width: `${88 - ((i * 13) % 45)}%` }} />
        ))}
        <span className="sr-only">{t("reviews.diff.loading")}</span>
      </div>
    );
  }
  if (error != null) {
    return (
      <div className={cn("rounded-lg border border-[var(--color-border)] bg-[var(--color-card)]", className)}>
        <EmptyState
          icon={AlertTriangleIcon}
          title={t("reviews.diff.errorTitle")}
          description={error}
          action={onRetry ? (
            <Button size="sm" variant="outline" onClick={onRetry}>{t("common.retry")}</Button>
          ) : undefined}
        />
      </div>
    );
  }
  if (!available || files.length === 0) {
    return (
      <div className={cn("rounded-lg border border-[var(--color-border)] bg-[var(--color-card)]", className)}>
        <EmptyState
          icon={FileDiffIcon}
          title={t(available ? "reviews.diff.noFiles" : "reviews.diff.empty")}
          description={t(available ? "reviews.diff.noFilesHint" : "reviews.diff.emptyHint")}
        />
      </div>
    );
  }

  if (fileMissing || !current) {
    return (
      <div className={cn("rounded-lg border border-[var(--color-border)] bg-[var(--color-card)]", className)}>
        <p className="px-3 py-6 text-center text-sm text-[var(--color-muted-foreground)]">
          {t("reviews.diff.lineOutside")}
        </p>
      </div>
    );
  }
  const openFile = current;
  const fileMarks = marksByFile.get(normPath(openFile.path)) ?? [];
  const marksAt = new Map<number, DiffMark[]>();
  for (const mk of fileMarks) marksAt.set(mk.line, [...(marksAt.get(mk.line) ?? []), mk]);

  const choose = (p: string) => {
    setPicked(p);
    setExpanded(null);
    onActivePathChange?.(p);
  };

  // The lines to draw: an excerpt trims every hunk to the window around its
  // line; otherwise the whole file, cut at FIRST_LINES until asked for.
  const { hunks: shownHunks, hidden } = windowHunks(
    openFile.hunks,
    excerpt ? { line: excerpt.line, context: excerpt.context ?? 4 } : null,
    expanded === openFile.path || excerpt ? Infinity : FIRST_LINES,
  );
  const excerptMissing = Boolean(excerpt) && shownHunks.length === 0;

  const onFileListKey = (e: React.KeyboardEvent<HTMLUListElement>) => {
    const buttons = [...e.currentTarget.querySelectorAll<HTMLButtonElement>("button")];
    const at = buttons.indexOf(document.activeElement as HTMLButtonElement);
    const to = listKeyTarget(e.key, at, buttons.length);
    if (to === null || at < 0) return;
    e.preventDefault();
    buttons[to]?.focus();
  };
  const onBodyKey = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
    const heads = [...e.currentTarget.querySelectorAll<HTMLElement>("[data-hunk]")];
    const at = heads.indexOf(document.activeElement as HTMLElement);
    const to = hunkKeyTarget(e.key, at, heads.length);
    if (to === null) return;
    e.preventDefault();
    heads[to]?.focus();
    heads[to]?.scrollIntoView({ block: "nearest", inline: "nearest" });
  };

  const fileOptions = files.map((f) => {
    const n = marksByFile.get(normPath(f.path))?.length ?? 0;
    return { value: f.path, label: f.path, hint: n > 0 ? String(n) : `+${f.added} −${f.removed}` };
  });

  return (
    <div className={cn("grid min-w-0 gap-3", !excerpt && "md:grid-cols-[15rem_minmax(0,1fr)]", className)}>
      {!excerpt && (
        <>
          <div className="md:hidden" role="group" aria-label={t("reviews.diff.fileList")}>
            <Select
              className="w-full"
              value={openFile.path}
              onChange={choose}
              options={fileOptions}
              placeholder={t("reviews.diff.pickFile")}
            />
          </div>
          <nav
            aria-label={t("reviews.diff.fileList")}
            className="hidden max-h-[32rem] min-w-0 overflow-y-auto rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-1 md:block"
          >
            <ul className="flex flex-col" onKeyDown={onFileListKey}>
              {files.map((f) => {
                const n = marksByFile.get(normPath(f.path))?.length ?? 0;
                const active = f.path === openFile.path;
                const slash = f.path.lastIndexOf("/");
                const dir = slash >= 0 ? f.path.slice(0, slash + 1) : "";
                const base = slash >= 0 ? f.path.slice(slash + 1) : f.path;
                return (
                  <li key={f.path}>
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={() => choose(f.path)}
                      aria-current={active ? "true" : undefined}
                      title={f.path}
                      className={cn(
                        "flex h-auto w-full min-w-0 items-center justify-start gap-2 whitespace-normal rounded-md px-2 py-1.5 text-left text-dense font-normal sm:h-auto",
                        active && "bg-[var(--color-selected)] text-[var(--color-foreground)]",
                      )}
                    >
                      <span className="min-w-0 flex-1 truncate">
                        <span className="text-[var(--color-subtle-foreground)]">{dir}</span>
                        <span className={cn(active && "font-medium")}>{base}</span>
                      </span>
                      {n > 0 && (
                        <span className={cn("inline-flex shrink-0 items-center gap-0.5 rounded-md px-1 text-2xs font-semibold tabular-nums", MARK_SOFT[worst(marksByFile.get(normPath(f.path)) ?? [])])}>
                          <SeverityIcon severity={worst(marksByFile.get(normPath(f.path)) ?? [])} />
                          <span aria-hidden>{n}</span>
                          <span className="sr-only">{t("reviews.diff.findingsInFile", { count: n })}</span>
                        </span>
                      )}
                    </Button>
                  </li>
                );
              })}
            </ul>
          </nav>
        </>
      )}

      <div className="min-w-0 overflow-hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-card)]">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-[var(--color-border)] bg-[var(--color-muted)] px-3 py-2 text-dense">
          <FileStatusIcon file={openFile} />
          <span className="min-w-0 flex-1 break-all font-mono font-medium">{openFile.path}</span>
          {openFile.status !== "modified" && (
            <span className="text-xs text-[var(--color-muted-foreground)]">
              {t(`reviews.diff.${openFile.status}`)}
            </span>
          )}
          <span className="font-mono text-xs tabular-nums">
            <span aria-hidden>
              <span className="text-[var(--color-success)]">+{openFile.added}</span>{" "}
              <span className="text-[var(--color-destructive)]">−{openFile.removed}</span>
            </span>
            <span className="sr-only">
              {t("reviews.diff.srCounts", { added: openFile.added, removed: openFile.removed })}
            </span>
          </span>
        </div>
        {/* The box scrolls sideways; the page never does. */}
        <div ref={bodyRef} tabIndex={0} role="region" aria-label={openFile.path}
          aria-describedby={shownHunks.length > 1 ? keysHintId : undefined}
          aria-keyshortcuts={shownHunks.length > 1 ? "n p" : undefined}
          onKeyDown={shownHunks.length > 1 ? onBodyKey : undefined}
          className="max-h-[36rem] overflow-auto focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--color-ring)]">
          {shownHunks.length > 1 && (
            <span id={keysHintId} className="sr-only">{t("reviews.diff.keysHint")}</span>
          )}
          {openFile.binary || shownHunks.length === 0 ? (
            <p className="px-3 py-6 text-center text-sm text-[var(--color-muted-foreground)]">
              {openFile.binary
                ? t("reviews.diff.binary")
                : excerptMissing ? t("reviews.diff.lineOutside") : t("reviews.diff.noHunks")}
            </p>
          ) : (
            <div className="w-max min-w-full font-mono text-xs leading-5">
              {shownHunks.map((h, hi) => (
                <div key={`${h.header}-${hi}`}>
                  <div
                    data-hunk={hi}
                    tabIndex={-1}
                    className="scroll-mt-16 bg-[var(--color-info-soft)] px-3 py-0.5 text-[var(--color-info)] focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--color-ring)]"
                  >
                    <span className="sr-only">
                      {t("reviews.diff.hunkOf", { n: hi + 1, total: shownHunks.length })}{" "}
                    </span>
                    {h.header}
                  </div>
                  {h.lines.map((l, li) => {
                    const here = l.newNo != null && l.kind !== "del" ? marksAt.get(l.newNo) : undefined;
                    const focused = focusAt != null && l.newNo === focusAt;
                    return (
                      <div
                        key={li}
                        data-new-line={l.newNo ?? undefined}
                        // The line "View in Changes" points at takes the focus;
                        // scroll-mt keeps it clear of the sticky top bar.
                        tabIndex={focused && !excerpt ? -1 : undefined}
                        className={cn(
                          "flex scroll-mt-16 border-l-2 border-transparent",
                          l.kind === "add" && "bg-[var(--color-success-soft)]",
                          l.kind === "del" && "bg-[var(--color-destructive-soft)]",
                          here && MARK_EDGE[worst(here)],
                          focused && "outline outline-2 -outline-offset-2 outline-[var(--color-ring)]",
                        )}
                      >
                        <span aria-hidden className="w-11 shrink-0 select-none pr-2 text-right tabular-nums text-[var(--color-subtle-foreground)]">
                          {l.oldNo ?? ""}
                        </span>
                        <span aria-hidden className="w-11 shrink-0 select-none pr-2 text-right tabular-nums text-[var(--color-subtle-foreground)]">
                          {l.newNo ?? ""}
                        </span>
                        <span className="grid w-6 shrink-0 place-items-center">
                          {here && here.map((mk) => {
                            const icon = <SeverityIcon severity={mk.severity} className="size-3.5" />;
                            return onSelectMark ? (
                              <Button
                                key={mk.id}
                                type="button"
                                variant="ghost"
                                onClick={() => onSelectMark(mk)}
                                title={mk.label}
                                aria-label={mk.label}
                                // 24px: the WCAG 2.2 minimum target. A line
                                // with a mark grows by the 4px it needs.
                                className={cn("size-6 h-6 w-6 rounded p-0 hover:bg-transparent sm:h-6 sm:w-6", MARK_TEXT[mk.severity])}
                              >
                                {icon}
                              </Button>
                            ) : (
                              <span key={mk.id} title={mk.label} role="img" aria-label={mk.label}
                                className={MARK_TEXT[mk.severity]}>
                                {icon}
                              </span>
                            );
                          })}
                        </span>
                        {/* The +/− is drawn for the eye and said in words for
                            a screen reader; the line numbers are not read. */}
                        <span aria-hidden className="w-4 shrink-0 select-none text-[var(--color-muted-foreground)]">
                          {l.kind === "add" ? "+" : l.kind === "del" ? "−" : ""}
                        </span>
                        <span className="whitespace-pre pr-4">
                          {l.kind !== "ctx" && (
                            <span className="sr-only">
                              {t(l.kind === "add" ? "reviews.diff.srAdded" : "reviews.diff.srRemoved")}{" "}
                            </span>
                          )}
                          {l.text || " "}
                        </span>
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>
          )}
        </div>
        {hidden > 0 && (
          <div className="border-t border-[var(--color-border)] p-2 text-center">
            <Button size="sm" variant="outline" onClick={() => {
              setExpanded(openFile.path);
              // The button goes away with the click: keep the focus in the diff.
              requestAnimationFrame(() => bodyRef.current?.focus({ preventScroll: true }));
            }}>
              {t("reviews.diff.showMore", { count: hidden })}
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
