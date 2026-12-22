"use client";

/**
 * CodeViewer: text that is code, with a path above it and line numbers beside
 * it.
 *
 *   header   the file path in the mono face (truncates, full path on hover),
 *            "Copy" for the whole text
 *   body     one row per line: number, then text. Rows named in `highlight`
 *            sit on a soft ground. The body scrolls inside itself, in both
 *            directions, or wraps when `wrap` is set; the page never scrolls
 *            sideways because of it.
 *
 * Line numbers are not part of the text: selecting and copying a block gives
 * the code without them. Colours come from the theme tokens and carry no
 * meaning that the text does not (a comment is also italic).
 */

import { useMemo, useState } from "react";
import { CheckIcon, CopyIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { copyText } from "@/lib/copy";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import {
  gutterWidth, highlightSet, languageOf, splitLines, tokenizeLine, type TokenKind,
} from "@/components/code-viewer-logic";

const KIND_CLASS: Record<TokenKind, string> = {
  plain: "",
  keyword: "text-[var(--color-info)]",
  string: "text-[var(--color-success)]",
  number: "text-[var(--color-attention)]",
  comment: "italic text-[var(--color-muted-foreground)]",
};

export function CodeViewer({
  code,
  path,
  startLine = 1,
  highlight,
  wrap = false,
  language,
  maxHeightClass = "max-h-[28rem]",
  label,
  className,
}: {
  code: string;
  /** Shown above the text; also decides the language when `language` is not given. */
  path?: string;
  /** The number of the first line (a snippet that starts at line 40). */
  startLine?: number;
  /** Lines to mark, by their number in the file: a list, or a range. */
  highlight?: readonly number[] | { from: number; to: number };
  wrap?: boolean;
  language?: string;
  /** Tailwind max-height class for the body. */
  maxHeightClass?: string;
  /** Accessible name of the text region when there is no path. */
  label?: string;
  className?: string;
}) {
  const t = useT();
  const [copied, setCopied] = useState<"idle" | "done" | "failed">("idle");
  const lines = useMemo(() => splitLines(code), [code]);
  const lang = language ?? languageOf(path);
  const marked = useMemo(() => highlightSet(highlight), [highlight]);
  const width = gutterWidth(startLine, lines.length);

  const copy = async () => {
    const ok = await copyText(code);
    setCopied(ok ? "done" : "failed");
    window.setTimeout(() => setCopied("idle"), 2000);
  };
  const copyLabel = path ? t("ui.forms.code.copyNamed", { label: path }) : t("ui.forms.code.copy");

  return (
    <figure
      className={cn(
        "m-0 min-w-0 overflow-hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-card)]",
        className,
      )}
    >
      <figcaption className="flex min-w-0 items-center gap-2 border-b border-[var(--color-border)] bg-[var(--color-muted)] py-1 pl-3 pr-1">
        <span title={path} className="min-w-0 flex-1 truncate font-mono text-xs text-[var(--color-muted-foreground)]">
          {path ?? label ?? ""}
        </span>
        {copied === "failed" && (
          <span className="text-xs font-medium text-[var(--color-destructive)]">{t("ui.forms.code.failed")}</span>
        )}
        {copied === "done" && (
          <span className="text-xs font-medium text-[var(--color-success)]">{t("ui.forms.code.copied")}</span>
        )}
        <Button type="button" variant="ghost" size="icon-sm" aria-label={copyLabel} title={copyLabel} onClick={() => void copy()}>
          {copied === "done" ? <CheckIcon className="text-[var(--color-success)]" /> : <CopyIcon />}
        </Button>
        <span role="status" aria-live="polite" className="sr-only">
          {copied === "done" ? t("ui.forms.code.copied") : copied === "failed" ? t("ui.forms.code.failed") : ""}
        </span>
      </figcaption>
      <pre
        tabIndex={0}
        aria-label={path ?? label ?? t("ui.forms.code.block")}
        className={cn(
          "m-0 overflow-auto py-2 font-mono text-dense leading-relaxed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--color-ring)]",
          maxHeightClass,
        )}
      >
        <code className={cn("block min-w-full", wrap ? "w-full" : "w-max")}>
          {lines.map((text, i) => {
            const number = startLine + i;
            return (
              <span
                key={i}
                data-line={number}
                data-marked={marked.has(number) ? "true" : undefined}
                className={cn(
                  "flex",
                  marked.has(number) && "bg-[var(--color-warning-soft)] shadow-[inset_2px_0_0_var(--color-warning)]",
                )}
              >
                <span
                  aria-hidden
                  style={{ minWidth: `${width + 2}ch` }}
                  className={cn(
                    "sticky left-0 shrink-0 select-none px-2 text-right text-[var(--color-subtle-foreground)]",
                    marked.has(number) ? "bg-[var(--color-warning-soft)]" : "bg-[var(--color-card)]",
                  )}
                >
                  {number}
                </span>
                {/* The ground and the bar are not read out, and the numbers are
                    hidden: say which lines are marked. Not selectable, so a
                    copied block is still just the code. */}
                {marked.has(number) && (
                  <span className="sr-only select-none">{t("ui.forms.code.highlightedLine", { line: number })}</span>
                )}
                <span className={cn("min-w-0 flex-1 px-2", wrap ? "whitespace-pre-wrap break-words" : "whitespace-pre")}>
                  {tokenizeLine(text, lang).map((tok, k) => (
                    <span key={k} className={KIND_CLASS[tok.kind]}>{tok.text}</span>
                  ))}
                  {text === "" && "\u200b"}
                </span>
              </span>
            );
          })}
        </code>
      </pre>
    </figure>
  );
}
