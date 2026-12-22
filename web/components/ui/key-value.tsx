"use client";

import * as React from "react";
import { CheckIcon, CopyIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import { copyText } from "@/lib/copy";
import { useT } from "@/lib/i18n";

export type KeyValueItem = {
  /** The caption: "Branch", "Commit". Also names the copy button. */
  key: string;
  /** Text, a link, a StatusPill. */
  value: React.ReactNode;
  /** An identifier (a SHA, an id, a path): mono and small. */
  mono?: boolean;
  /** Adds a copy button that appears on hover and on focus. `true` copies
   *  the value when it is a string; a string is copied as it is. */
  copy?: string | true;
};

/**
 * Rows of caption and value: the facts about one object. The key column is
 * 88 to 120px in muted caption type; values are small text, or small mono for
 * identifiers, which may carry a copy button. Flat, so it sits in a panel, a
 * rail or a page body alike.
 */
export function KeyValueList({
  items,
  initialCopied,
  className,
}: {
  items: KeyValueItem[];
  /** Show the "Copied" state on the item with this key (a gallery, a test). */
  initialCopied?: string;
  className?: string;
}) {
  // No margin utility here: preflight already zeroes the <dl>'s default margin,
  // and a class like `m-0` outranks the parent's `space-y-*` (a zero-specificity
  // :where() rule in Tailwind 4), which glued the list to the heading after it.
  return (
    <dl className={cn("space-y-2", className)}>
      {items.map((item) => (
        <KeyValueRow key={item.key} item={item} copiedAtStart={initialCopied === item.key} />
      ))}
    </dl>
  );
}

function KeyValueRow({ item, copiedAtStart }: { item: KeyValueItem; copiedAtStart: boolean }) {
  const t = useT();
  const [copied, setCopied] = React.useState(copiedAtStart);
  const timer = React.useRef<number | undefined>(undefined);
  React.useEffect(() => () => window.clearTimeout(timer.current), []);

  const text = item.copy === true ? (typeof item.value === "string" ? item.value : "") : item.copy;

  const copy = async () => {
    if (!text) return;
    if (await copyText(text)) {
      setCopied(true);
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setCopied(false), 1500);
    }
  };

  return (
    <div className="group grid grid-cols-[minmax(5.5rem,7.5rem)_minmax(0,1fr)] items-baseline gap-x-3">
      <dt className="text-xs text-[var(--color-muted-foreground)]">{item.key}</dt>
      <dd className={cn("m-0 flex min-w-0 items-baseline gap-1", item.mono ? "font-mono text-xs" : "text-dense")}>
        <span className={cn("min-w-0", item.mono ? "break-all" : "break-words")}>{item.value}</span>
        {text && (
          <>
            <button
              type="button"
              onClick={copy}
              aria-label={t("ui.data.kv.copy", { key: item.key })}
              className={cn(
                "-my-1 inline-grid size-6 shrink-0 place-items-center self-center rounded-sm text-[var(--color-muted-foreground)] transition-[opacity,color,background-color] hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)] focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]",
                copied ? "opacity-100" : "opacity-0 group-hover:opacity-100 [@media(hover:none)]:opacity-100",
              )}
            >
              {copied ? <CheckIcon aria-hidden className="size-3.5" /> : <CopyIcon aria-hidden className="size-3.5" />}
            </button>
            <span role="status" className={copied ? "shrink-0 font-sans text-xs text-[var(--color-muted-foreground)]" : "sr-only"}>
              {copied ? t("ui.data.kv.copied") : ""}
            </span>
          </>
        )}
      </dd>
    </div>
  );
}
