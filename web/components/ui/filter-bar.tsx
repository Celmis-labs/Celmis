"use client";

/**
 * FilterBar: one row of narrowing controls above a table.
 *
 *   SearchField, then up to four filter Selects (more fold into "More
 *   filters"), active-filter chips with a remove button, and on the right a
 *   sort Select and a view-options menu.
 *
 * Below 768px the row is the SearchField and one "Filters (2)" button that
 * opens a full-screen sheet holding every control. The component keeps no
 * state about the values: the page owns them (usually in the URL, see
 * `useUrlFilters`), and "no filter" is the empty string.
 */

import * as React from "react";
import { ChevronDownIcon, SlidersHorizontalIcon, XIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n";
import { Button } from "./button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "./dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./dropdown-menu";
import { Label } from "./label";
import { SearchField } from "./search-field";
import { Select, type SelectOption } from "./select";
import { activeChips, splitFilters } from "./filter-bar-logic";

export type FilterDef = {
  id: string;
  /** "Status": names the Select, heads its sheet row and starts its chip. */
  label: string;
  /** The empty string means "all". */
  value: string;
  /** The choices, without the "all" row: the bar adds it. */
  options: SelectOption[];
  onChange: (value: string) => void;
  /** The "all" row's text; defaults to "All {label}". */
  allLabel?: string;
};

export type ViewGroup = {
  id: string;
  label: string;
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
};

export type FilterBarProps = {
  search?: {
    value: string;
    onChange: (value: string) => void;
    placeholder?: string;
    label?: string;
    /** Listen for "/" on the page. Only one search field per page should. */
    shortcut?: boolean;
  };
  filters?: FilterDef[];
  /** How many Selects sit in the bar before the rest fold. */
  maxVisible?: number;
  sort?: { value: string; options: SelectOption[]; onChange: (value: string) => void; label?: string };
  /** Groups of radio choices in the view-options menu (density, columns). */
  viewOptions?: ViewGroup[];
  /** Pin one layout; "auto" follows the viewport. */
  layout?: "auto" | "wide" | "compact";
  /** Start with the folded filters showing. */
  defaultMoreOpen?: boolean;
  /** Clears every filter in one step. Give it when the filters live in the
   *  URL (`useUrlFilters().clear`): calling each `onChange("")` in turn would
   *  issue several navigations from the same stale query. */
  onClearAll?: () => void;
  /** Extra controls at the right end. */
  actions?: React.ReactNode;
  className?: string;
};

const SELECT_CLASS = "w-full min-w-0 md:w-auto md:min-w-[8.5rem] md:max-w-[14rem]";

function withAll(f: FilterDef, t: ReturnType<typeof useT>): SelectOption[] {
  return [{ value: "", label: f.allLabel ?? t("ui.data.filter.all", { label: f.label }) }, ...f.options];
}

export function FilterBar({
  search,
  filters = [],
  maxVisible = 4,
  sort,
  viewOptions,
  layout = "auto",
  defaultMoreOpen = false,
  onClearAll,
  actions,
  className,
}: FilterBarProps) {
  const t = useT();
  const [moreOpen, setMoreOpen] = React.useState(defaultMoreOpen);
  const [sheetOpen, setSheetOpen] = React.useState(false);
  // The sheet is opened from state, not a DialogTrigger, so Radix has no
  // opener to give focus back to: name it here.
  const sheetTrigger = React.useRef<HTMLButtonElement>(null);
  const moreId = React.useId();

  const { shown, more } = splitFilters(filters, maxVisible);
  const chips = activeChips(filters);
  const moreActive = more.filter((f) => f.value !== "").length;

  // Which of the two arrangements is visible is decided by CSS (or pinned by
  // `layout`), so the server and the first client render agree.
  const wideOnly = layout === "wide";
  const compactOnly = layout === "compact";
  const wideCls = compactOnly ? "hidden" : wideOnly ? "flex" : "hidden md:flex";
  const compactCls = wideOnly ? "hidden" : compactOnly ? "inline-flex" : "inline-flex md:hidden";

  const filterSelect = (f: FilterDef, id?: string) => (
    <Select
      key={f.id}
      id={id}
      value={f.value}
      onChange={f.onChange}
      options={withAll(f, t)}
      placeholder={f.label}
      aria-label={f.label}
      className={SELECT_CLASS}
    />
  );

  const viewMenu = viewOptions && viewOptions.length > 0 && (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm" aria-label={t("ui.data.filter.viewOptions")}>
          <SlidersHorizontalIcon aria-hidden />
          <span className="hidden lg:inline">{t("ui.data.filter.view")}</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="min-w-[12rem]">
        {viewOptions.map((g, i) => (
          <React.Fragment key={g.id}>
            {i > 0 && <DropdownMenuSeparator />}
            <DropdownMenuLabel className="text-xs font-normal text-[var(--color-muted-foreground)]">{g.label}</DropdownMenuLabel>
            <DropdownMenuRadioGroup value={g.value} onValueChange={g.onChange}>
              {g.options.map((o) => (
                <DropdownMenuRadioItem key={o.value} value={o.value}>
                  {o.label}
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
          </React.Fragment>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );

  const sheetCount = chips.length;

  return (
    <div className={cn("space-y-2", className)}>
      <div role="group" aria-label={t("ui.data.filter.group")} className="flex flex-wrap items-center gap-2">
        {search && (
          <SearchField
            value={search.value}
            onChange={search.onChange}
            placeholder={search.placeholder}
            label={search.label}
            shortcut={search.shortcut}
            className={cn("min-w-0", compactOnly ? "flex-1" : "flex-1 md:w-72 md:flex-none")}
          />
        )}

        {/* Wide: the Selects themselves. */}
        <div className={cn("flex-wrap items-center gap-2", wideCls)}>
          {shown.map((f) => filterSelect(f))}
          {more.length > 0 && (
            <Button
              variant="outline"
              size="sm"
              aria-expanded={moreOpen}
              aria-controls={moreId}
              onClick={() => setMoreOpen((v) => !v)}
            >
              {moreActive > 0 ? t("ui.data.filter.moreCount", { count: moreActive }) : t("ui.data.filter.more")}
              <ChevronDownIcon aria-hidden className={cn("transition-transform", moreOpen && "rotate-180")} />
            </Button>
          )}
        </div>

        {/* Wide: sort, view options, extras, pushed to the right. */}
        <div className={cn("ml-auto flex-wrap items-center gap-2", wideCls)}>
          {sort && (
            <Select
              value={sort.value}
              onChange={sort.onChange}
              options={sort.options}
              placeholder={sort.label ?? t("ui.data.filter.sort")}
              aria-label={sort.label ?? t("ui.data.filter.sortLabel")}
              className={SELECT_CLASS}
            />
          )}
          {viewMenu}
          {actions}
        </div>

        {/* Compact: one button for everything else. */}
        {(filters.length > 0 || sort || viewOptions?.length) && (
          <Button ref={sheetTrigger} variant="outline" size="sm" className={compactCls} onClick={() => setSheetOpen(true)}>
            <SlidersHorizontalIcon aria-hidden />
            {sheetCount > 0 ? t("ui.data.filter.filtersCount", { count: sheetCount }) : t("ui.data.filter.filters")}
          </Button>
        )}
      </div>

      {more.length > 0 && moreOpen && (
        <div id={moreId} className={cn("flex-wrap items-center gap-2", wideCls)}>
          {more.map((f) => filterSelect(f))}
        </div>
      )}

      {chips.length > 0 && (
        <ul role="list" aria-label={t("ui.data.filter.chips")} className="m-0 flex list-none flex-wrap items-center gap-1.5 p-0">
          {chips.map((c) => {
            const f = filters.find((x) => x.id === c.id)!;
            const text = t("ui.data.filter.chip", { filter: c.filterLabel, value: c.valueLabel });
            return (
              <li key={c.id}>
                <span className="inline-flex items-center gap-1 rounded-sm bg-[var(--color-muted)] py-0.5 pl-2 pr-0.5 text-xs leading-4 text-[var(--color-foreground)]">
                  {text}
                  <button
                    type="button"
                    aria-label={t("ui.data.filter.removeChip", { label: text })}
                    onClick={() => f.onChange("")}
                    className="grid size-6 place-items-center rounded-sm text-[var(--color-muted-foreground)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] md:size-5"
                  >
                    <XIcon aria-hidden className="size-3" />
                  </button>
                </span>
              </li>
            );
          })}
          {chips.length > 1 && (
            <li>
              <Button variant="ghost" size="xs" onClick={() => (onClearAll ? onClearAll() : filters.forEach((f) => f.value !== "" && f.onChange("")))}>
                {t("ui.data.filter.clearAll")}
              </Button>
            </li>
          )}
        </ul>
      )}

      <Dialog open={sheetOpen} onOpenChange={setSheetOpen}>
        <DialogContent
          className="left-0 top-0 h-dvh max-h-none w-full max-w-none translate-x-0 translate-y-0 content-start rounded-none sm:rounded-none"
          onCloseAutoFocus={(e) => {
            e.preventDefault();
            sheetTrigger.current?.focus();
          }}
        >
          <DialogHeader>
            <DialogTitle>{t("ui.data.filter.sheetTitle")}</DialogTitle>
            <DialogDescription className="sr-only">{t("ui.data.filter.sheetHint")}</DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            {filters.map((f) => (
              <SheetRow key={f.id} label={f.label}>
                {(id, labelId) => (
                  <Select id={id} aria-labelledby={labelId} value={f.value} onChange={f.onChange} options={withAll(f, t)} placeholder={f.label} className="w-full" />
                )}
              </SheetRow>
            ))}
            {sort && (
              <SheetRow label={sort.label ?? t("ui.data.filter.sortLabel")}>
                {(id, labelId) => <Select id={id} aria-labelledby={labelId} value={sort.value} onChange={sort.onChange} options={sort.options} className="w-full" />}
              </SheetRow>
            )}
            {viewOptions?.map((g) => (
              <SheetRow key={g.id} label={g.label}>
                {(id, labelId) => <Select id={id} aria-labelledby={labelId} value={g.value} onChange={g.onChange} options={g.options} className="w-full" />}
              </SheetRow>
            ))}
          </div>
          <DialogFooter className="sticky bottom-0 -mx-4 border-t border-[var(--color-border)] bg-[var(--color-popover)] px-4 pt-3">
            <DialogClose asChild>
              <Button className="w-full sm:w-auto">{t("ui.data.filter.apply")}</Button>
            </DialogClose>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

/** A labelled row of the phone sheet. The Select is named through
 *  `aria-labelledby` (label, then value): a <label> alone would name the button
 *  "Status" and drop the value it shows. The label is also bound by `htmlFor`,
 *  but a click on it does not open the Select: the menu opens on pointerdown or
 *  a key, not on the click a label passes on to its button. */
function SheetRow({ label, children }: { label: string; children: (id: string, labelId: string) => React.ReactNode }) {
  const id = React.useId();
  const labelId = React.useId();
  return (
    <div className="space-y-1.5">
      <Label id={labelId} htmlFor={id} className="text-[var(--color-muted-foreground)]">
        {label}
      </Label>
      {children(id, labelId)}
    </div>
  );
}
