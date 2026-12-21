"use client";

/**
 * "Filtered by: Surface: PR review ✕ · Repository: acme/api ✕   Clear all",
 * one line above the figures, so nobody reads a filtered number as the
 * workspace total. Nothing is drawn while no filter is on.
 */

import { XIcon } from "lucide-react";

import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { Tag } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

import { FILTER_LABEL, surfaceLabel } from "./usage-labels";
import { activeFilterKeys, type FilterKey, type Filters } from "./usage-logic";

export function FilterChips({ filters, onRemove, onClear, className }: {
  filters: Filters;
  className?: string;
  onRemove: (key: FilterKey) => void;
  onClear: () => void;
}) {
  const t = useT();
  const keys = activeFilterKeys(filters);
  if (keys.length === 0) return null;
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
                  variant="ghost"
                  size="icon-sm"
                  className="size-6 sm:size-6 md:size-5"
                  aria-label={t("admin.usage.removeFilter", { name: t(FILTER_LABEL[k]) })}
                  onClick={() => onRemove(k)}
                >
                  <XIcon aria-hidden className="size-3" />
                </Button>
              </Tag>
            </li>
          );
        })}
      </ul>
      <Button variant="ghost" size="xs" className="ml-auto" onClick={onClear}>
        {t("admin.usage.clearFilters")}
      </Button>
    </div>
  );
}
