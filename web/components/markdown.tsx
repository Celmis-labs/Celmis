"use client";

/**
 * Themed markdown renderer for assistant answers (Q&A chat).
 *
 * Built on react-markdown + remark-gfm with a component map wired to the
 * app's theme tokens. Inline code that looks like a file citation
 * (`repo/path/file.ts:123` or `file.ts#L12`) renders as a button that jumps
 * to /search pre-filled with the file's basename — the search page already
 * resolves files to provider links.
 *
 * Images load from wherever the text says, so text somebody else wrote can make
 * a viewer's browser call an address of its choosing just by being opened.
 * `images="alt"` renders every image as its alt text (and, where it is not
 * already inside a link, a plain link to it that only a click follows): the
 * text of a knowledge pack is shown that way.
 */

import { createContext, useContext } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { useRouter } from "next/navigation";

import { useT } from "@/lib/i18n";
import { imageAsText } from "@/lib/markdown-image";
import { cn } from "@/lib/utils";

/** `repo/path/to/file.ts:123`, `path.py#L12`, `web/lib/api.ts` … */
const FILE_CITE_RE =
  /^[\w./-]+\.(ts|tsx|py|go|rs|js|jsx|md|json|yml|yaml|sql|css)(#L\d+|:\d+)?$/;

/** True inside a link, where a second link would be an anchor in an anchor. */
const InsideLink = createContext(false);

/** An image shown as text: its alt text, and a link to it that is followed only
 *  by a click. Nothing is fetched. */
function ImageAsText({ alt, src }: { alt?: string; src?: string | Blob }) {
  const insideLink = useContext(InsideLink);
  const { text, href } = imageAsText(typeof src === "string" ? src : "", alt ?? "");
  if (!href || insideLink) return text ? <span className="italic">{text}</span> : null;
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="text-[var(--color-primary)] italic underline underline-offset-2 hover:opacity-80"
    >
      {text}
    </a>
  );
}

type HeadingTag = "h1" | "h2" | "h3" | "h4" | "h5" | "h6";

/** The tag a markdown heading of `level` gets when `#` stands at `baseLevel`:
 *  under a page's h1 and a note's h2, `#` is an h3. Never past h6. */
export function headingTag(level: number, baseLevel: number): HeadingTag {
  return `h${Math.min(6, Math.max(1, level + baseLevel - 1))}` as HeadingTag;
}

const imageAsTextComponent: NonNullable<Components["img"]> = ({ alt, src }) => (
  <ImageAsText alt={alt} src={src} />
);

export function Markdown({
  text,
  className,
  images = "show",
  baseLevel = 1,
}: {
  text: string;
  className?: string;
  /** `"alt"`: show an image as its alt text instead of loading it. */
  images?: "show" | "alt";
  /** The heading level a markdown `#` gets, so the text's headings sit under
   *  the page's own (a note under its h2 passes 3). The look stays the same. */
  baseLevel?: number;
}) {
  const router = useRouter();
  const t = useT();
  const H = (level: number) => headingTag(level, baseLevel);

  const openCitation = (raw: string) => {
    const withoutLine = raw.replace(/(#L\d+|:\d+)$/, "");
    const basename = withoutLine.split("/").pop() ?? withoutLine;
    router.push(`/search?q=${encodeURIComponent(basename)}`);
  };

  return (
    <div className={cn("space-y-2 text-sm leading-relaxed break-words", className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) => (
            <a
              href={href}
              target="_blank"
              rel="noreferrer"
              className="text-[var(--color-primary)] underline underline-offset-2 hover:opacity-80"
            >
              <InsideLink.Provider value>{children}</InsideLink.Provider>
            </a>
          ),
          ...(images === "alt" ? { img: imageAsTextComponent } : {}),
          code: ({ className: codeClass, children }) => {
            const content = String(children ?? "");
            // Block code (fenced) carries a language-* class or newlines;
            // everything else is inline.
            const isBlock = /language-/.test(codeClass ?? "") || content.includes("\n");
            if (!isBlock && FILE_CITE_RE.test(content.trim())) {
              return (
                <button
                  type="button"
                  onClick={() => openCitation(content.trim())}
                  className="inline break-all rounded bg-[var(--color-muted)] px-1 py-0.5 font-mono text-[0.85em] text-[var(--color-primary)] underline underline-offset-2 hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--color-background)]"
                >
                  {content.trim()}
                </button>
              );
            }
            return (
              <code
                className={cn(
                  "rounded bg-[var(--color-muted)] px-1 py-0.5 font-mono text-[0.85em]",
                  codeClass,
                )}
              >
                {children}
              </code>
            );
          },
          // A block that scrolls sideways takes the focus, so the arrow keys
          // can scroll it in every browser, not only in Chromium.
          pre: ({ children }) => (
            <pre
              tabIndex={0}
              role="region"
              aria-label={t("ui.forms.code.block")}
              className="overflow-x-auto rounded-md border border-[var(--color-border)] bg-[var(--color-muted)] p-3 text-xs leading-relaxed [&_code]:bg-transparent [&_code]:p-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
            >
              {children}
            </pre>
          ),
          table: ({ children }) => (
            // The wrapper could scroll, but `w-full` meant the table never
            // asked to be wider than it: on a phone a ten-column table
            // squeezed every cell to about one character instead. min-w-max
            // lets it take its natural width so the wrapper actually scrolls,
            // and `w-full` stays as the floor so a two-column table still
            // fills the line on a desktop.
            <div
              tabIndex={0}
              role="region"
              aria-label={t("ui.markdown.table")}
              className="w-full overflow-x-auto overscroll-x-contain rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
            >
              <table className="w-full min-w-max border-collapse text-xs">{children}</table>
            </div>
          ),
          th: ({ children }) => (
            <th className="whitespace-nowrap border-b border-[var(--color-border)] px-2 py-1 text-left font-semibold">
              {children}
            </th>
          ),
          td: ({ children }) => (
            <td className="border-b border-[var(--color-border)]/50 px-2 py-1 align-top [overflow-wrap:normal]">
              {children}
            </td>
          ),
          ul: ({ children }) => <ul className="list-disc space-y-1 pl-5">{children}</ul>,
          ol: ({ children }) => <ol className="list-decimal space-y-1 pl-5">{children}</ol>,
          blockquote: ({ children }) => (
            <blockquote className="border-l-2 border-[var(--color-border)] pl-3 text-[var(--color-muted-foreground)]">
              {children}
            </blockquote>
          ),
          h1: ({ children }) => { const T = H(1); return <T className="text-base font-semibold">{children}</T>; },
          h2: ({ children }) => { const T = H(2); return <T className="text-sm font-semibold">{children}</T>; },
          h3: ({ children }) => { const T = H(3); return <T className="text-sm font-semibold">{children}</T>; },
          h4: ({ children }) => { const T = H(4); return <T className="text-sm font-medium">{children}</T>; },
          h5: ({ children }) => { const T = H(5); return <T>{children}</T>; },
          h6: ({ children }) => { const T = H(6); return <T>{children}</T>; },
          hr: () => <hr className="border-[var(--color-border)]" />,
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}
