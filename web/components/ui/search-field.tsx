"use client";

import * as React from "react";
import { SearchIcon, XIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n";
import { isTypingTarget } from "./data-table-logic";
import { isSearchShortcut } from "./filter-bar-logic";

/**
 * The search box above a list: icon, input, a "/" hint that doubles as the
 * shortcut that focuses it, and a clear button once there is text.
 *
 * Esc in the box clears it; Esc in an empty box leaves it. The shortcut is
 * heard on the whole page, so a page shows one SearchField with it on.
 */
export function SearchField({
  value,
  onChange,
  placeholder,
  label,
  shortcut = true,
  className,
  id,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  /** The accessible name; also the placeholder when none is given. */
  label?: string;
  /** Listen for "/" on the page and show its hint. */
  shortcut?: boolean;
  className?: string;
  id?: string;
}) {
  const t = useT();
  const ref = React.useRef<HTMLInputElement>(null);
  const name = label ?? t("ui.data.search.label");

  React.useEffect(() => {
    if (!shortcut) return;
    const onKey = (e: KeyboardEvent) => {
      if (!isSearchShortcut({ key: e.key, ctrlKey: e.ctrlKey, metaKey: e.metaKey, altKey: e.altKey, defaultPrevented: e.defaultPrevented, target: e.target as HTMLElement | null })) return;
      e.preventDefault();
      ref.current?.focus();
      ref.current?.select();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [shortcut]);

  return (
    <div role="search" className={cn("relative w-full", className)}>
      <SearchIcon aria-hidden className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-[var(--color-muted-foreground)]" />
      <input
        ref={ref}
        id={id}
        type="text"
        inputMode="search"
        enterKeyHint="search"
        autoComplete="off"
        spellCheck={false}
        value={value}
        aria-label={name}
        aria-keyshortcuts={shortcut ? "/" : undefined}
        placeholder={placeholder ?? name}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== "Escape" || !isTypingTarget(e.target as HTMLElement)) return;
          if (value) {
            e.preventDefault();
            e.stopPropagation();
            onChange("");
          } else {
            ref.current?.blur();
          }
        }}
        className="flex h-11 w-full rounded-lg border border-[var(--color-input)] bg-[var(--color-card)] pl-9 pr-9 text-base shadow-[var(--shadow-xs)] transition-[color,background-color,border-color,box-shadow] duration-150 placeholder:text-[var(--color-subtle-foreground)] hover:border-[var(--color-muted-foreground)] focus-visible:border-[var(--color-ring)] focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-[var(--color-ring)]/25 sm:h-9 sm:text-sm"
      />
      {value ? (
        <button
          type="button"
          aria-label={t("ui.data.search.clear")}
          onClick={() => {
            onChange("");
            ref.current?.focus();
          }}
          className="absolute right-1.5 top-1/2 grid size-8 -translate-y-1/2 place-items-center rounded-md text-[var(--color-muted-foreground)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:size-7"
        >
          <XIcon aria-hidden className="size-4" />
        </button>
      ) : (
        shortcut && (
          <kbd
            aria-hidden
            className="pointer-events-none absolute right-2.5 top-1/2 hidden h-5 min-w-5 -translate-y-1/2 place-items-center rounded-sm border border-[var(--color-border-strong)] bg-[var(--color-muted)] px-1 font-mono text-2xs text-[var(--color-muted-foreground)] md:grid"
          >
            /
          </kbd>
        )
      )}
    </div>
  );
}
