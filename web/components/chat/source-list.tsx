"use client";

import Link from "next/link";
import { FileTextIcon, FileCodeIcon } from "lucide-react";

import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { sourceHref, type SourceEntry } from "./sources";

/**
 * Numbered sources of one answer: a path (and line range) in mono, a marker
 * for the ones the answer's text names, and a link that opens the file.
 *
 * A source opens through the search page today, which resolves a file name to
 * the file; when the shared CodeViewer lands, `hrefFor` is replaced by an
 * `onOpen` that opens it in a sheet.
 */
export function SourceList({
  sources,
  hrefFor = sourceHref,
  repoLabel,
  className,
}: {
  sources: SourceEntry[];
  hrefFor?: (e: SourceEntry) => string;
  /** `owner/name` for a repository slug. */
  repoLabel?: (slug: string) => string;
  className?: string;
}) {
  const t = useT();
  if (sources.length === 0) {
    return <p className={cn("text-sm text-[var(--color-muted-foreground)]", className)}>{t("projects.ask.noSources")}</p>;
  }
  return (
    <ol className={cn("space-y-1", className)}>
      {sources.map((s) => (
        <li key={s.id}>
          <Link
            href={hrefFor(s)}
            className="group flex min-h-11 items-start gap-2.5 rounded-lg px-2 py-2 text-xs transition-colors hover:bg-[var(--color-accent)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:min-h-0"
          >
            <span
              aria-hidden
              className="mt-px grid size-5 shrink-0 place-items-center rounded-md bg-[var(--color-secondary)] text-2xs font-semibold text-[var(--color-muted-foreground)]"
            >
              {s.n}
            </span>
            <span className="min-w-0 flex-1">
              <span className="flex items-start gap-1.5">
                {s.kind === "doc" ? (
                  <FileTextIcon aria-hidden className="mt-0.5 size-3.5 shrink-0 text-[var(--color-muted-foreground)]" />
                ) : (
                  <FileCodeIcon aria-hidden className="mt-0.5 size-3.5 shrink-0 text-[var(--color-muted-foreground)]" />
                )}
                <span className="min-w-0 break-all font-mono text-[var(--color-foreground)] group-hover:underline">
                  {s.path}
                  {s.line ? <span className="text-[var(--color-muted-foreground)]">:{s.line}</span> : null}
                </span>
              </span>
              <span className="mt-0.5 flex flex-wrap gap-x-2 pl-5 text-2xs text-[var(--color-muted-foreground)]">
                {s.kind === "doc" && <span>{t("projects.ask.sourceDoc")}</span>}
                {s.repo && <span>{repoLabel ? repoLabel(s.repo) : s.repo}</span>}
                {s.cited && <span>{t("projects.ask.sourceCited")}</span>}
              </span>
            </span>
          </Link>
        </li>
      ))}
    </ol>
  );
}
