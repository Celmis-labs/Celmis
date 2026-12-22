"use client";

/**
 * "Filtered by: Surface: PR review ✕ · Repository: acme/api ✕   Clear all",
 * one line above the figures, so nobody reads a filtered number as the
 * workspace total. Nothing is drawn while no filter is on.
 *
 * Removing a chip takes its button off the page, so focus is put back on
 * purpose: on the next chip's remove button, else the previous one, else
 * (the last chip, or "Clear all") on the control named by `fallbackFocusId`.
 */

import { useEffect, useRef } from "react";
import { XIcon } from "lucide-react";

import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { Tag } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

import { FILTER_LABEL, surfaceLabel } from "./usage-labels";
import { activeFilterKeys, focusAfterRemove, type FilterKey, type Filters } from "./usage-logic";

export function FilterChips({ filters, onRemove, onClear, fallbackFocusId, className }: {
  filters: Filters;
  className?: string;
  onRemove: (key: FilterKey) => void;
  onClear: () => void;
  /** The element to focus once no chip is left. */
  fallbackFocusId?: string;
}) {
  const t = useT();
  const keys = activeFilterKeys(filters);
  const buttons = useRef(new Map<FilterKey, HTMLButtonElement>());
  // Where focus should land after the next render: a chip, or the fallback.
  const pending = useRef<FilterKey | "fallback" | null>(null);
  const shown = keys.join(",");

  useEffect(() => {
    const target = pending.current;
    if (target === null) return;
    pending.current = null;
    const el = target === "fallback"
      ? (fallbackFocusId ? document.getElementById(fallbackFocusId) : null)
      : buttons.current.get(target);
    el?.focus();
  }, [shown, fallbackFocusId]);

  if (keys.length === 0) return null;

  const remove = (k: FilterKey) => {
    pending.current = focusAfterRemove(keys, k) ?? "fallback";
    onRemove(k);
  };
  const clear = () => {
    pending.current = "fallback";
    onClear();
  };

  return (
    <div className={cn("flex flex-wrap items-center gap-x-2 gap-y-1.5", className)}>
      <span className="text-sm text-[var(--color-muted-foreground)]">{t("admin.usage.filteredBy")}</span>
      <ul role="list" aria-label={t("ui.data.filter.chips")} className="m-0 flex list-none flex-wrap items-center gap-1.5 p-0">
        {keys.map((k) => {
          const value = k === "surface" ? surfaceLabel(filters[k]!, t) : filters[k]!;
          const text = t("ui.data.filter.chip", { filter: t(FILTER_LABEL[k]), value });
          return (
            <li key={k}>
              <Tag className="gap-0.5 py-0 pr-0.5 text-[var(--color-foreground)]">
                <span className="max-w-xs truncate">{text}</span>
                <Button
                  ref={(el) => {
                    if (el) buttons.current.set(k, el);
                    else buttons.current.delete(k);
                  }}
                  variant="ghost"
                  size="icon-sm"
                  // 24px at every width: the smallest target WCAG 2.5.8 allows.
                  className="size-6 sm:size-6"
                  aria-label={t("admin.usage.removeFilter", { name: t(FILTER_LABEL[k]) })}
                  onClick={() => remove(k)}
                >
                  <XIcon aria-hidden className="size-3" />
                </Button>
              </Tag>
            </li>
          );
        })}
      </ul>
      <Button variant="ghost" size="xs" className="ml-auto" onClick={clear}>
        {t("admin.usage.clearFilters")}
      </Button>
    </div>
  );
}
