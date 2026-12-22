"use client";

/**
 * A small styled single-select built on the Radix dropdown menu, so it matches
 * the app's theme instead of falling back to the native OS <select> chrome.
 */

import * as React from "react";
import { CheckIcon, ChevronDownIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./dropdown-menu";

export type SelectOption = {
  value: string;
  label: string;
  /** Heading this option sits under. Options carrying the same group are
   *  listed together, in first-seen order; a list where nothing sets it
   *  renders exactly as before. */
  group?: string;
  /** Muted text after the label — a count, a state, anything secondary. */
  hint?: string;
  /** Listed but not choosable, struck through. For a value that EXISTS and
   *  must stay visible — a reasoning level the provider refused — rather than
   *  one that should not be offered at all. Silently omitting it is how an
   *  option vanished from a dropdown between two page loads with no reason,
   *  no date and no remedy; a struck row with a hint says what happened. It
   *  can still be the current value: the trigger shows whatever is selected,
   *  and a saved value is not unsaved by becoming unselectable. */
  disabled?: boolean;
};

/** Options in first-seen group order. Ungrouped options keep a null heading,
 *  which is how a plain list stays a plain list. */
function groupOptions(options: SelectOption[]): Array<[string | null, SelectOption[]]> {
  const order: Array<string | null> = [];
  const byGroup = new Map<string | null, SelectOption[]>();
  for (const o of options) {
    const g = o.group ?? null;
    if (!byGroup.has(g)) {
      byGroup.set(g, []);
      order.push(g);
    }
    byGroup.get(g)!.push(o);
  }
  return order.map((g) => [g, byGroup.get(g)!]);
}

export function Select({
  value,
  onChange,
  options,
  className,
  placeholder = "Select…",
  disabled = false,
  id,
  "aria-label": ariaLabel,
  "aria-labelledby": ariaLabelledBy,
}: {
  value: string;
  onChange: (v: string) => void;
  options: SelectOption[];
  className?: string;
  placeholder?: string;
  disabled?: boolean;
  /** Lands on the trigger button so a <Label htmlFor> actually binds to it. */
  id?: string;
  /** What the select chooses ("Event"), for a trigger with no visible label.
   *  The trigger is read as this name followed by the current value ("Event
   *  auth.login"), not as the value alone. */
  "aria-label"?: string;
  /** The id of a visible label; read the same way, label then value. Takes
   *  precedence over `aria-label` and over a <Label htmlFor>, which on a
   *  button would replace the value instead of naming it. */
  "aria-labelledby"?: string;
}) {
  const current = options.find((o) => o.value === value);
  const nameId = React.useId();
  const valueId = React.useId();
  // Name, then value: a button's own name would otherwise replace the text
  // showing the current choice, or be that text alone.
  const labelledBy = ariaLabelledBy
    ? `${ariaLabelledBy} ${valueId}`
    : ariaLabel
      ? `${nameId} ${valueId}`
      : undefined;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild disabled={disabled}>
        <button
          type="button"
          id={id}
          aria-labelledby={labelledBy}
          disabled={disabled}
          className={cn(
            "flex h-11 items-center justify-between gap-2 rounded-lg border border-[var(--color-input)] bg-[var(--color-card)] px-3 text-base shadow-[var(--shadow-xs)] sm:h-9 sm:text-sm transition-[border-color,box-shadow] duration-150 hover:border-[var(--color-muted-foreground)] focus:outline-none focus-visible:border-[var(--color-ring)] focus-visible:ring-[3px] focus-visible:ring-[var(--color-ring)]/25 data-[state=open]:border-[var(--color-ring)] disabled:cursor-not-allowed disabled:opacity-50",
            className,
          )}
        >
          {ariaLabel && !ariaLabelledBy && (
            // Referenced by aria-labelledby, which reads hidden text too.
            <span id={nameId} hidden>{ariaLabel}</span>
          )}
          <span id={valueId} className={cn(
            "truncate",
            !current && "text-[var(--color-muted-foreground)]",
            // The current value is one the list no longer lets you choose —
            // shown struck on the trigger too, so the conflict is visible
            // with the menu closed.
            current?.disabled && "line-through",
          )}>
            {current?.label ?? placeholder}
          </span>
          <ChevronDownIcon className="h-3.5 w-3.5 shrink-0 text-[var(--color-muted-foreground)] transition-transform duration-200 ease-out-quint [[data-state=open]>&]:rotate-180" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="start"
        className="max-h-[60vh] min-w-[var(--radix-dropdown-menu-trigger-width)] overflow-y-auto"
      >
        {groupOptions(options).map(([group, items], gi) => (
          // aria-label rather than a label/aria-labelledby pair: the heading is
          // decorative markup inside the menu, and naming the group directly is
          // what a screen reader announces on entering it.
          <DropdownMenuGroup key={group ?? `__${gi}`} aria-label={group ?? undefined}>
            {group && (
              <>
                {gi > 0 && <DropdownMenuSeparator />}
                <DropdownMenuLabel className="text-xs font-normal text-[var(--color-muted-foreground)]">
                  {group}
                </DropdownMenuLabel>
              </>
            )}
            {items.map((o) => (
              <DropdownMenuItem
                key={o.value}
                disabled={o.disabled}
                onSelect={() => onChange(o.value)}
                className="flex items-center justify-between gap-6"
              >
                <span className="flex min-w-0 items-baseline gap-2">
                  <span className={cn("truncate", o.disabled && "line-through")}>{o.label}</span>
                  {o.hint && (
                    <span className="shrink-0 text-xs text-[var(--color-muted-foreground)]">
                      {o.hint}
                    </span>
                  )}
                </span>
                {o.value === value && (
                  <CheckIcon className="h-3.5 w-3.5 shrink-0 text-[var(--color-primary)]" />
                )}
              </DropdownMenuItem>
            ))}
          </DropdownMenuGroup>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
