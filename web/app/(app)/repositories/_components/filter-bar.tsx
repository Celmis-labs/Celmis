"use client";

// Page-local until the shared FilterBar (F2) lands; replace then.

import { SearchIcon, SlidersHorizontalIcon, XIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, type SelectOption } from "@/components/ui/select";

export type FilterDef = {
  id: string;
  /** Names the control for assistive technology; the trigger shows the value. */
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: SelectOption[];
  /** The value that means "not filtering". */
  neutral: string;
};

/**
 * One row of narrowing controls: search first, then the filters, then whatever
 * the page puts on the right. `/` focuses the search from anywhere on the page
 * that is not already a text field. Below `sm` the filters fold into one
 * "Filters (n)" button so the search keeps the whole row.
 */
export function FilterBar({
  search, onSearch, searchLabel, searchPlaceholder, filters, trailing,
}: {
  search: string;
  onSearch: (v: string) => void;
  searchLabel: string;
  searchPlaceholder: string;
  filters: FilterDef[];
  trailing?: React.ReactNode;
}) {
  const t = useT();
  const ref = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const active = filters.filter((f) => f.value !== f.neutral).length;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return;
      const el = e.target as HTMLElement | null;
      // Only a place that takes text keeps the "/": a row checkbox or a
      // radio does not, so the shortcut still reaches the search from there.
      const textInput = el instanceof HTMLInputElement
        && !["checkbox", "radio", "button", "submit", "reset", "range", "color", "file", "image"].includes(el.type);
      if (el && (el.isContentEditable || textInput || /^(TEXTAREA|SELECT)$/.test(el.tagName))) return;
      // A dialog or menu on top owns the keyboard; the page behind it does not.
      if (e.defaultPrevented || el?.closest("[role=dialog],[role=menu],[role=listbox]")) return;
      e.preventDefault();
      ref.current?.focus();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const controls = filters.map((f) => (
    <div key={f.id} role="group" aria-label={f.label}>
      <Select
        value={f.value}
        onChange={f.onChange}
        options={f.options}
        className={cn("w-full sm:w-auto sm:min-w-32", f.value !== f.neutral && "border-[var(--color-primary)]")}
      />
    </div>
  ));

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-48 flex-1 sm:max-w-sm">
          <SearchIcon aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-[var(--color-muted-foreground)]" />
          <Input
            ref={ref}
            type="search"
            name="repo-search"
            autoComplete="off"
            spellCheck={false}
            value={search}
            onChange={(e) => onSearch(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Escape") onSearch(""); }}
            className="pl-8 pr-8 [&::-webkit-search-cancel-button]:hidden"
            placeholder={searchPlaceholder}
            aria-label={searchLabel}
            aria-keyshortcuts="/"
          />
          {search ? (
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={() => { onSearch(""); ref.current?.focus(); }}
              aria-label={t("repositories.clearSearch")}
              className="absolute right-1 top-1/2 -translate-y-1/2"
            >
              <XIcon aria-hidden />
            </Button>
          ) : (
            <kbd aria-hidden className="pointer-events-none absolute right-2 top-1/2 hidden -translate-y-1/2 rounded border border-[var(--color-border-strong)] px-1.5 font-mono text-2xs text-[var(--color-subtle-foreground)] sm:block">
              /
            </kbd>
          )}
        </div>
        <div className="hidden items-center gap-2 sm:flex">{controls}</div>
        {filters.length > 0 && (
          <Button
            type="button"
            variant="outline"
            className="sm:hidden"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
          >
            <SlidersHorizontalIcon />
            {t("repositories.filters")}{active > 0 ? ` (${active})` : ""}
          </Button>
        )}
        {trailing && <div className="ml-auto flex items-center gap-2">{trailing}</div>}
      </div>
      {open && <div className="grid gap-2 sm:hidden">{controls}</div>}
    </div>
  );
}
