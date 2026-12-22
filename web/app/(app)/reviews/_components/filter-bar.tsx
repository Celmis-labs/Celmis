"use client";
// Page-local until the shared FilterBar (F2) lands; replace then.

import { useEffect, useRef, useState } from "react";
import { SearchIcon, XIcon } from "lucide-react";

import { useT } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, type SelectOption } from "@/components/ui/select";

export type FilterSpec = {
  id: string;
  /** Names the control for assistive technology. */
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: SelectOption[];
};

/** A search field and a row of single-choice filters. "/" focuses the search
 *  from anywhere that is not a field; "Clear" appears once something is set. */
export function FilterBar({
  search, filters, onClear, canClear,
}: {
  search: { value: string; onChange: (v: string) => void; placeholder: string; label: string };
  filters: FilterSpec[];
  onClear: () => void;
  canClear: boolean;
}) {
  const t = useT();
  const ref = useRef<HTMLInputElement>(null);
  // The field keeps its own text while typing; the URL follows after a pause,
  // so a keystroke never waits on a navigation. A change that comes from the
  // outside (Clear, Back) replaces the text.
  const [text, setText] = useState(search.value);
  const lastSent = useRef(search.value);
  const onChange = useRef(search.onChange);
  useEffect(() => { onChange.current = search.onChange; });
  useEffect(() => {
    if (search.value !== lastSent.current) {
      lastSent.current = search.value;
      setText(search.value);
    }
  }, [search.value]);
  useEffect(() => {
    if (text === lastSent.current) return;
    const id = setTimeout(() => {
      lastSent.current = text;
      onChange.current(text);
    }, 250);
    return () => clearTimeout(id);
  }, [text]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return;
      const el = e.target as HTMLElement | null;
      if (el && (el.isContentEditable || /^(input|textarea|select)$/i.test(el.tagName))) return;
      // A dialog or menu on top owns the keyboard; the page behind it does not.
      if (e.defaultPrevented || el?.closest("[role=dialog],[role=menu],[role=listbox]")) return;
      e.preventDefault();
      ref.current?.focus();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  return (
    <div role="search" className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
      <div className="relative min-w-0 sm:w-80">
        <SearchIcon aria-hidden className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-[var(--color-subtle-foreground)]" />
        <Input
          ref={ref}
          type="search"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={search.placeholder}
          aria-label={search.label}
          aria-keyshortcuts="/"
          className="pl-9"
        />
      </div>
      <div className="grid grid-cols-1 gap-2 min-[480px]:grid-cols-3 sm:flex sm:flex-wrap sm:items-center">
        {filters.map((f) => (
          <div key={f.id} aria-label={f.label} role="group" className="min-w-0">
            <Select
              className="w-full sm:w-44"
              value={f.value}
              onChange={f.onChange}
              options={f.options}
              placeholder={f.label}
            />
          </div>
        ))}
      </div>
      {canClear && (
        <Button type="button" variant="ghost" size="sm" onClick={() => { setText(""); lastSent.current = ""; onClear(); }} className="self-start">
          <XIcon aria-hidden />
          {t("reviews.runs.clearFilters")}
        </Button>
      )}
    </div>
  );
}
