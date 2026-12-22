"use client";

/**
 * DataTable: every collection in the product, in one row height and one
 * behaviour.
 *
 * Built on the table primitives in ./table, so its markup is a real <table>
 * on a desktop. Below 768px each row becomes a small card (two lines from the
 * two highest-priority columns, then a mono meta line) so the page never
 * scrolls sideways.
 *
 *   rows            typed by the caller; `rowId` gives each a stable id
 *   columns         priority, alignment, mono, optional sort
 *   open a row      `rowHref` (a real link, cmd-click works) or `onOpen`
 *   row menu        `rowMenu`: the last cell, on the dropdown-menu primitive
 *   selection       `selectable`; the toolbar becomes "3 selected · … · Clear"
 *   second line     `rowDetail`: a failure reason under its row
 *   groups          `groupBy`: rows under headings that expand and collapse
 *   footer          `pagination`: range and Previous / Next, controlled
 *   states          loading (skeleton after `loadingDelayMs`), empty,
 *                   filtered-empty and error, all inside the frame
 *
 * Keyboard (focus on a row): arrows or j/k move, Home/End jump, Enter opens,
 * x selects, Shift+x selects a range, Esc clears the selection. Nothing is
 * taken from a text field, and a control inside a row keeps its own keys.
 * The handler sits on the rows, not on the page, so it works only where the
 * table is.
 */

import * as React from "react";
import Link from "next/link";
import {
  ArrowDownIcon,
  ArrowUpDownIcon,
  ArrowUpIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  MoreHorizontalIcon,
} from "lucide-react";

import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n";
import { useIsDesktop } from "@/lib/use-media-query";
import { Button } from "./button";
import { Checkbox } from "./checkbox";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./dropdown-menu";
import { Skeleton } from "./skeleton";
import { Table, TBody, TD, TH, THead, TR } from "./table";
import {
  INITIAL_TABLE_STATE,
  type TableState,
  ariaSort,
  groupRows,
  isInteractiveTarget,
  isTypingTarget,
  nextSort,
  pickCardColumns,
  rovingIndex,
  skeletonVisible,
  tableKeyAction,
  tableReducer,
  type SortDirection,
} from "./data-table-logic";

export type DataTableColumn<T> = {
  id: string;
  cell: (row: T) => React.ReactNode;
  /** 1 is kept longest on a phone. Defaults to the column's position. */
  priority?: number;
  /** Numbers: right-aligned, tabular figures. */
  numeric?: boolean;
  align?: "start" | "end";
  /** Identifiers, hashes, paths: mono, small. */
  mono?: boolean;
  sortable?: boolean;
  /** Width classes for the column, e.g. "w-40". */
  className?: string;
  /** The cell's content is the row's link when the row has an `href`. At
   *  most one column; a cell that holds its own links must not be it. */
  link?: boolean;
  /** Leave the column out of the phone layout. */
  cards?: "hide";
} & (
  | {
      /** The head cell. A plain string also names the sort button. */
      header: string;
      label?: string;
    }
  | {
      header: Exclude<React.ReactNode, string>;
      /** The column's name for assistive technology (the sort button). */
      label: string;
    }
);

export type RowMenuItem = {
  id: string;
  label: string;
  onSelect: () => void;
  icon?: React.ReactNode;
  destructive?: boolean;
  disabled?: boolean;
  /** A rule above this item. */
  separatorBefore?: boolean;
};

export type DataTablePagination = {
  from: number;
  to: number;
  /** Omit when the total is unknown: the footer then shows "from–to". */
  total?: number;
  hasPrevious: boolean;
  hasNext: boolean;
  onPrevious: () => void;
  onNext: () => void;
};

export type BulkContext = { ids: string[]; clear: () => void };

export type DataTableProps<T> = {
  /** Names the table for assistive technology. */
  label: string;
  columns: DataTableColumn<T>[];
  rows: readonly T[];
  rowId: (row: T) => string;
  /** What names a row for a screen reader ("Select acme/api", "Actions for acme/api"). */
  rowLabel: (row: T) => string;

  rowHref?: (row: T) => string | undefined;
  onOpen?: (row: T) => void;
  /** The row whose side panel is open: drawn selected, `aria-current`. */
  openId?: string | null;
  rowMenu?: (row: T) => RowMenuItem[];
  /** A second line under the row (a failure reason). Return null for none. */
  rowDetail?: (row: T) => React.ReactNode;
  /** Replace the phone layout's mono meta line. */
  cardMeta?: (row: T) => React.ReactNode;

  selectable?: boolean;
  /** Rows selected at the start (a gallery, a restored view). */
  initialSelectedIds?: readonly string[];
  onSelectionChange?: (ids: string[]) => void;
  /** Actions of the bulk bar; the count and "Clear" are the table's. */
  bulkActions?: (ctx: BulkContext) => React.ReactNode;

  groupBy?: (row: T) => string;
  groupLabel?: (key: string, rows: T[]) => React.ReactNode;
  defaultCollapsedGroups?: readonly string[];

  sort?: { column: string; direction: SortDirection } | null;
  onSortChange?: (next: { column: string; direction: SortDirection }) => void;

  pagination?: DataTablePagination;
  /** Above the header row; replaced by the bulk bar while rows are selected. */
  toolbar?: React.ReactNode;

  loading?: boolean;
  /** How long loading must last before the skeleton shows. 0 shows it at
   *  once (a gallery, a test). */
  loadingDelayMs?: number;
  skeletonRows?: number;
  empty?: React.ReactNode;
  filteredEmpty?: React.ReactNode;
  /** True when a filter is on, so an empty list is "no matches", not "none yet". */
  filtered?: boolean;
  error?: React.ReactNode;

  /** "auto" follows the viewport; the other two pin a layout. */
  layout?: "auto" | "table" | "cards";
  className?: string;
};

const ROW_FOCUS =
  "focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[var(--color-ring)]";

/** A control inside a row: a click on it is its own, not a row click. */
const OWN_CLICK = "a,button,input,label,select,textarea,[role=menuitem],[role=menu],[data-no-open]";

function useDelayedLoading(loading: boolean, delayMs: number): boolean {
  const [elapsed, setElapsed] = React.useState(0);
  React.useEffect(() => {
    if (!loading || delayMs <= 0) return;
    const id = window.setTimeout(() => setElapsed(delayMs), delayMs);
    return () => {
      window.clearTimeout(id);
      setElapsed(0);
    };
  }, [loading, delayMs]);
  return delayMs <= 0 ? loading : skeletonVisible(loading, elapsed, delayMs);
}

export function DataTable<T>(props: DataTableProps<T>) {
  const {
    label, columns, rows, rowId, rowLabel, rowHref, onOpen, openId, rowMenu, rowDetail, cardMeta,
    selectable = false, initialSelectedIds, onSelectionChange, bulkActions,
    groupBy, groupLabel, defaultCollapsedGroups,
    sort, onSortChange, pagination, toolbar,
    loading = false, loadingDelayMs = 1000, skeletonRows = 8,
    empty, filteredEmpty, filtered = false, error, layout = "auto", className,
  } = props;
  const t = useT();
  const desktop = useIsDesktop();
  const asTable = layout === "table" || (layout === "auto" && desktop);

  const [state, dispatch] = React.useReducer(
    tableReducer,
    initialSelectedIds,
    (ids): TableState => (ids?.length ? { ...INITIAL_TABLE_STATE, selected: new Set(ids) } : INITIAL_TABLE_STATE),
  );
  const [collapsed, setCollapsed] = React.useState<ReadonlySet<string>>(() => new Set(defaultCollapsedGroups));
  const bodyRef = React.useRef<HTMLElement | null>(null);
  const focusAfter = React.useRef(false);

  // Rows in display order, group headings left out and collapsed groups skipped:
  // the keyboard moves through exactly what is on screen.
  const groups = React.useMemo(
    () => (groupBy ? groupRows(rows, groupBy) : null),
    [rows, groupBy],
  );
  const visible = React.useMemo<T[]>(
    () => (groups ? groups.filter((g) => !collapsed.has(g.key)).flatMap((g) => g.rows) : [...rows]),
    [groups, collapsed, rows],
  );
  const ids = React.useMemo(() => visible.map(rowId), [visible, rowId]);
  const indexOfRow = React.useMemo(() => new Map(visible.map((r, i) => [r, i])), [visible]);

  // Forget selected rows that have left the list (next page, new filter).
  const allIds = React.useMemo(() => rows.map(rowId), [rows, rowId]);
  React.useEffect(() => {
    dispatch({ type: "prune", ids: allIds });
  }, [allIds]);

  const lastReported = React.useRef(state.selected);
  React.useEffect(() => {
    if (lastReported.current === state.selected) return;
    lastReported.current = state.selected;
    onSelectionChange?.([...state.selected]);
  }, [state.selected, onSelectionChange]);

  React.useEffect(() => {
    if (!focusAfter.current || state.active < 0) return;
    focusAfter.current = false;
    bodyRef.current?.querySelector<HTMLElement>(`[data-row-index="${state.active}"]`)?.focus();
  }, [state.active]);

  const showSkeleton = useDelayedLoading(loading && rows.length === 0, loadingDelayMs);
  const clear = React.useCallback(() => dispatch({ type: "clear" }), []);

  /** `from` is any element inside the row: its real link is the one followed,
   *  so client-side navigation and the browser's own link handling both work. */
  const open = (row: T, from: HTMLElement, newTab = false) => {
    const href = rowHref?.(row);
    if (href) {
      if (newTab) window.open(href, "_blank", "noopener");
      else {
        const link = from.closest("[data-row-id]")?.querySelector<HTMLElement>("a[data-row-link]");
        if (link) link.click();
        else window.location.assign(href);
      }
      return;
    }
    onOpen?.(row);
  };

  const openable = Boolean(onOpen || rowHref);

  const onKeyDown = (e: React.KeyboardEvent<HTMLElement>) => {
    if (e.defaultPrevented) return;
    // React events cross portals: a key in an open row menu must stay there.
    if (!e.currentTarget.contains(e.target as Node)) return;
    const target = e.target as HTMLElement;
    // A row checkbox is not a text field for "/", but the table's own keys
    // still leave every control inside a row alone.
    if (isTypingTarget(target) || target.tagName === "INPUT") return;
    const action = tableKeyAction(e);
    if (!action) return;
    const onRow = target.hasAttribute("data-row-index");
    switch (action) {
      case "next":
      case "prev":
        e.preventDefault();
        focusAfter.current = true;
        dispatch({ type: "move", delta: action === "next" ? 1 : -1, ids });
        break;
      case "first":
      case "last":
        e.preventDefault();
        focusAfter.current = true;
        dispatch({ type: "edge", to: action, ids });
        break;
      case "open": {
        if (!onRow || !openable) return;
        const row = visible[Number(target.getAttribute("data-row-index"))];
        if (row) {
          e.preventDefault();
          open(row, target);
        }
        break;
      }
      case "toggle":
      case "range":
        if (!selectable || !onRow || isInteractiveTarget(target)) return;
        e.preventDefault();
        dispatch({ type: action, ids });
        break;
      case "clear":
        // Esc belongs to a panel or a menu when there is nothing to clear.
        if (state.selected.size === 0) return;
        e.preventDefault();
        clear();
        break;
    }
  };

  const rowProps = (row: T, index: number) => {
    const id = rowId(row);
    const selected = state.selected.has(id);
    const current = openId != null && openId === id;
    // `active` may point past the rows on screen (a group collapsed): clamp
    // so exactly one row stays in the tab order.
    const roving = index === rovingIndex(state.active, visible.length);
    return {
      "data-row-id": id,
      "data-row-index": index,
      "data-selected": selected ? "true" : undefined,
      "aria-current": current ? ("true" as const) : undefined,
      tabIndex: roving ? 0 : -1,
      onFocus: (e: React.FocusEvent<HTMLElement>) => {
        if (e.target === e.currentTarget) dispatch({ type: "activate", index });
      },
      onClick: (e: React.MouseEvent<HTMLElement>) => {
        if (e.defaultPrevented || !openable) return;
        const el = e.target as HTMLElement;
        if (!e.currentTarget.contains(el) || el.closest(OWN_CLICK)) return;
        open(row, el, e.metaKey || e.ctrlKey);
      },
      className: cn(
        selected || current ? "bg-[var(--color-selected)] hover:bg-[var(--color-selected)]" : "hover:bg-[var(--color-accent)]/60",
        openable && "cursor-pointer",
        ROW_FOCUS,
      ),
      selected,
      id,
    };
  };

  const bulk = selectable && state.selected.size > 0;
  const hasRows = rows.length > 0;
  const stateSlot: React.ReactNode = error
    ? error
    : !hasRows && !loading
      ? filtered
        ? (filteredEmpty ?? empty)
        : empty
      : null;
  const showStateSlot = stateSlot != null && stateSlot !== false;

  const columnsCount = columns.length + (selectable ? 1 : 0) + (rowMenu ? 1 : 0);

  const selectCell = (row: T, index: number) => {
    const selected = state.selected.has(rowId(row));
    return (
      <label className="grid size-9 cursor-pointer place-items-center">
        <Checkbox
          checked={selected}
          aria-label={t("ui.data.table.selectRow", { name: rowLabel(row) })}
          onChange={() => undefined}
          onClick={(e) => dispatch({ type: "pick", index, ids, shift: e.shiftKey })}
          data-no-open
        />
      </label>
    );
  };

  const menuCell = (row: T) => {
    const items = rowMenu?.(row) ?? [];
    if (items.length === 0) return null;
    return (
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label={t("ui.data.table.rowActions", { name: rowLabel(row) })}
            className="grid size-9 place-items-center rounded-md text-[var(--color-muted-foreground)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] data-[state=open]:bg-[var(--color-accent)] sm:size-8"
          >
            <MoreHorizontalIcon aria-hidden className="size-4" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {items.map((item) => (
            <React.Fragment key={item.id}>
              {item.separatorBefore && <DropdownMenuSeparator />}
              <DropdownMenuItem
                disabled={item.disabled}
                onSelect={item.onSelect}
                className={cn("gap-2", item.destructive && "text-[var(--color-destructive)] focus:text-[var(--color-destructive)]")}
              >
                {item.icon}
                {item.label}
              </DropdownMenuItem>
            </React.Fragment>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    );
  };

  const linked = (row: T, content: React.ReactNode) => {
    const href = rowHref?.(row);
    if (!href) return content;
    return (
      <Link
        href={href}
        data-row-link
        className="rounded-sm font-medium text-[var(--color-foreground)] underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
      >
        {content}
      </Link>
    );
  };

  /** A row with an href but no link column still needs a real anchor for
   *  Enter and blank-area clicks to follow. It is out of the tab order. */
  const fallbackLink = (row: T) => {
    const href = rowHref?.(row);
    if (!href || columns.some((c) => c.link)) return null;
    return (
      <Link href={href} data-row-link tabIndex={-1} aria-hidden className="sr-only">
        {rowLabel(row)}
      </Link>
    );
  };

  const toggleGroup = (key: string) =>
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  // ─── table layout ─────────────────────────────────────────────────────
  const renderRowTable = (row: T) => {
    const index = indexOfRow.get(row) ?? 0;
    const rp = rowProps(row, index);
    const detail = rowDetail?.(row);
    return (
      <React.Fragment key={rp.id}>
        <TR
          data-row-id={rp["data-row-id"]}
          data-row-index={rp["data-row-index"]}
          data-selected={rp["data-selected"]}
          aria-current={rp["aria-current"]}
          tabIndex={rp.tabIndex}
          onFocus={rp.onFocus}
          onClick={rp.onClick}
          className={cn(rp.className, detail != null && "border-b-0")}
        >
          {selectable && <TD className="w-10 py-1.5 pl-3 pr-0 align-middle">{selectCell(row, index)}</TD>}
          {columns.map((c, ci) => (
            <TD
              key={c.id}
              className={cn(
                "px-4 py-3 align-middle",
                (c.numeric || c.align === "end") && "text-right",
                c.numeric && "tabular-nums",
                c.mono && "font-mono text-xs",
                c.className,
              )}
            >
              {c.link ? linked(row, c.cell(row)) : c.cell(row)}
              {ci === 0 && fallbackLink(row)}
            </TD>
          ))}
          {rowMenu && <TD className="w-12 py-1.5 pl-0 pr-3 text-right align-middle">{menuCell(row)}</TD>}
        </TR>
        {detail != null && (
          <TR className="hover:bg-transparent">
            <TD colSpan={columnsCount} className="px-4 pb-3 pt-0 text-xs text-[var(--color-muted-foreground)]">
              {selectable && <span className="inline-block w-6" aria-hidden />}
              {detail}
            </TD>
          </TR>
        )}
      </React.Fragment>
    );
  };

  const headCell = (c: DataTableColumn<T>) => {
    const sorted = sort?.column === c.id ? sort.direction : null;
    const name = c.label ?? (typeof c.header === "string" ? c.header : c.id);
    return (
      <TH
        key={c.id}
        scope="col"
        aria-sort={c.sortable ? ariaSort(sort, c.id) : undefined}
        className={cn("px-4", (c.numeric || c.align === "end") && "text-right", c.className)}
      >
        {c.sortable && onSortChange ? (
          <button
            type="button"
            onClick={() => onSortChange(nextSort(sort, c.id))}
            aria-label={t("ui.data.table.sortBy", { column: name })}
            className={cn(
              "-mx-1.5 inline-flex items-center gap-1 rounded-sm px-1.5 py-1 uppercase tracking-wide transition-colors hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]",
              sorted && "text-[var(--color-foreground)]",
            )}
          >
            {c.header}
            {sorted === "asc" ? (
              <ArrowUpIcon aria-hidden className="size-3" />
            ) : sorted === "desc" ? (
              <ArrowDownIcon aria-hidden className="size-3" />
            ) : (
              <ArrowUpDownIcon aria-hidden className="size-3 opacity-40" />
            )}
          </button>
        ) : (
          c.header
        )}
      </TH>
    );
  };

  const skeletonTable = (
    <>
      {Array.from({ length: skeletonRows }).map((_, i) => (
        <TR key={i} className="hover:bg-transparent">
          {selectable && <TD className="w-10 py-3 pl-3 pr-0"><Skeleton className="size-4" /></TD>}
          {columns.map((c, ci) => (
            <TD key={c.id} className="px-4 py-3 align-middle">
              <Skeleton
                className={cn("h-4", (c.numeric || c.align === "end") && "ml-auto")}
                style={{ width: `${ci === 0 ? 70 - ((i * 13) % 30) : 45 - ((i * 7 + ci * 5) % 25)}%` }}
              />
            </TD>
          ))}
          {rowMenu && <TD className="w-12 py-3 pl-0 pr-3" />}
        </TR>
      ))}
    </>
  );

  const slotRowTable = (
    <TR className="hover:bg-transparent">
      <TD colSpan={columnsCount}>{stateSlot}</TD>
    </TR>
  );

  const groupHeading = (key: string, groupRowsList: T[]) => {
    const isOpen = !collapsed.has(key);
    return (
      <button
        type="button"
        aria-expanded={isOpen}
        onClick={() => toggleGroup(key)}
        className="flex w-full items-center gap-2 px-4 py-2 text-left text-xs font-medium text-[var(--color-muted-foreground)] transition-colors hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--color-ring)]"
      >
        {isOpen ? <ChevronDownIcon aria-hidden className="size-3.5" /> : <ChevronRightIcon aria-hidden className="size-3.5" />}
        <span className="min-w-0 flex-1 truncate">{groupLabel ? groupLabel(key, groupRowsList) : key}</span>
        <span className="font-mono text-2xs tabular-nums">{groupRowsList.length}</span>
      </button>
    );
  };

  const tableBody = (
    <TBody ref={bodyRef as React.Ref<HTMLTableSectionElement>} onKeyDown={onKeyDown}>
      {showSkeleton && skeletonTable}
      {showStateSlot && slotRowTable}
      {!showSkeleton && !showStateSlot && groups
        ? groups.map((g) => (
            <React.Fragment key={g.key}>
              <TR className="bg-[var(--color-muted)]/50 hover:bg-[var(--color-muted)]/50">
                <TD colSpan={columnsCount} className="p-0">{groupHeading(g.key, g.rows)}</TD>
              </TR>
              {!collapsed.has(g.key) && g.rows.map(renderRowTable)}
            </React.Fragment>
          ))
        : null}
      {!showSkeleton && !showStateSlot && !groups && visible.map(renderRowTable)}
    </TBody>
  );

  // ─── cards layout ─────────────────────────────────────────────────────
  const { primary, secondary, meta } = pickCardColumns(columns);
  const renderRowCard = (row: T) => {
    const index = indexOfRow.get(row) ?? 0;
    const rp = rowProps(row, index);
    const detail = rowDetail?.(row);
    const metaNodes = cardMeta ? cardMeta(row) : meta.length ? meta.map((c) => c.cell(row)) : null;
    return (
      <li
        key={rp.id}
        data-row-id={rp["data-row-id"]}
        data-row-index={rp["data-row-index"]}
        data-selected={rp["data-selected"]}
        aria-current={rp["aria-current"]}
        tabIndex={rp.tabIndex}
        onFocus={rp.onFocus}
        onClick={rp.onClick}
        className={cn("flex items-start gap-2 border-b border-[var(--color-border)] px-3 py-3 last:border-0", rp.className)}
      >
        {selectable && <div className="-my-1 shrink-0">{selectCell(row, index)}</div>}
        <div className="min-w-0 flex-1 space-y-0.5">
          {primary && (
            <div className="truncate text-dense font-medium text-[var(--color-foreground)]">
              {primary.link ? linked(row, primary.cell(row)) : primary.cell(row)}
              {fallbackLink(row)}
            </div>
          )}
          {secondary && (
            <div className="truncate text-dense text-[var(--color-muted-foreground)]">
              {secondary.link ? linked(row, secondary.cell(row)) : secondary.cell(row)}
            </div>
          )}
          {metaNodes != null && (
            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-xs text-[var(--color-subtle-foreground)]">
              {Array.isArray(metaNodes)
                ? metaNodes.map((n, i) => <span key={i} className="min-w-0 truncate">{n}</span>)
                : metaNodes}
            </div>
          )}
          {detail != null && <div className="pt-1 text-xs text-[var(--color-muted-foreground)]">{detail}</div>}
        </div>
        {rowMenu && <div className="-my-1 -mr-1 shrink-0">{menuCell(row)}</div>}
      </li>
    );
  };

  const cardsBody = (
    <>
      {showSkeleton && (
        <ul role="list" className="m-0 list-none p-0">
          {Array.from({ length: skeletonRows }).map((_, i) => (
            <li key={i} className="space-y-1.5 border-b border-[var(--color-border)] px-3 py-3 last:border-0">
              <Skeleton className="h-4" style={{ width: `${70 - ((i * 13) % 30)}%` }} />
              <Skeleton className="h-3.5 w-1/2" />
              <Skeleton className="h-3 w-1/3" />
            </li>
          ))}
        </ul>
      )}
      {showStateSlot && <div>{stateSlot}</div>}
      {!showSkeleton && !showStateSlot && (
        <ul ref={bodyRef as React.Ref<HTMLUListElement>} role="list" aria-label={label} onKeyDown={onKeyDown} className="m-0 list-none p-0">
          {groups
            ? groups.map((g) => (
                <React.Fragment key={g.key}>
                  <li className="border-b border-[var(--color-border)] bg-[var(--color-muted)]/50">{groupHeading(g.key, g.rows)}</li>
                  {!collapsed.has(g.key) && g.rows.map(renderRowCard)}
                </React.Fragment>
              ))
            : visible.map(renderRowCard)}
        </ul>
      )}
    </>
  );

  // ─── frame ────────────────────────────────────────────────────────────
  const allSelected = ids.length > 0 && ids.every((id) => state.selected.has(id));
  const someSelected = !allSelected && ids.some((id) => state.selected.has(id));
  const headCheckRef = React.useRef<HTMLInputElement>(null);
  React.useEffect(() => {
    if (headCheckRef.current) headCheckRef.current.indeterminate = someSelected;
  }, [someSelected]);

  const selectAll = (
    <label className="grid size-9 cursor-pointer place-items-center">
      <Checkbox
        ref={headCheckRef}
        checked={allSelected}
        aria-label={t("ui.data.table.selectAll")}
        onChange={() => dispatch({ type: "all", ids })}
      />
    </label>
  );

  const barBase = "flex min-h-12 flex-wrap items-center gap-2 border-b border-[var(--color-border)] px-3 py-2";

  return (
    <div
      className={cn(
        "min-w-0 overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] text-[var(--color-card-foreground)] shadow-[var(--shadow-xs)]",
        className,
      )}
      aria-busy={loading || undefined}
    >
      {bulk ? (
        <div role="toolbar" aria-label={t("ui.data.table.bulkActions")} className={cn(barBase, "bg-[var(--color-selected)]")}>
          <span className="px-1 text-dense font-medium tabular-nums" role="status">
            {t("ui.data.table.selected", { count: state.selected.size })}
          </span>
          {bulkActions && (
            <div className="flex flex-wrap items-center gap-2">
              {bulkActions({ ids: [...state.selected], clear })}
            </div>
          )}
          <Button variant="ghost" size="sm" className="ml-auto" onClick={clear}>
            {t("ui.data.table.clear")}
          </Button>
        </div>
      ) : (
        toolbar != null && <div className={barBase}>{toolbar}</div>
      )}

      <div className="sr-only" role="status">
        {showSkeleton ? t("ui.data.table.loading") : ""}
      </div>

      {asTable ? (
        <Table aria-label={label} className="text-dense">
          <THead>
            <TR className="border-b border-[var(--color-border)] bg-[var(--color-muted)]/40">
              {selectable && <TH scope="col" className="w-10 pl-3 pr-0">{selectAll}</TH>}
              {columns.map(headCell)}
              {rowMenu && <TH scope="col" className="w-12 pl-0 pr-3"><span className="sr-only">{t("ui.data.table.actionsColumn")}</span></TH>}
            </TR>
          </THead>
          {tableBody}
        </Table>
      ) : (
        cardsBody
      )}

      {pagination && hasRows && !showStateSlot && (
        <nav
          aria-label={t("ui.data.table.pagination")}
          className="flex items-center justify-between gap-3 border-t border-[var(--color-border)] px-3 py-2"
        >
          <span className="text-xs tabular-nums text-[var(--color-muted-foreground)]">
            {pagination.total != null
              ? t("ui.data.table.range", { from: pagination.from, to: pagination.to, total: pagination.total })
              : t("ui.data.table.rangeOpen", { from: pagination.from, to: pagination.to })}
          </span>
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" disabled={!pagination.hasPrevious} onClick={pagination.onPrevious}>
              {t("ui.data.table.previous")}
            </Button>
            <Button variant="outline" size="sm" disabled={!pagination.hasNext} onClick={pagination.onNext}>
              {t("ui.data.table.next")}
            </Button>
          </div>
        </nav>
      )}
    </div>
  );
}
