"use client";

// Page-local: no shared component for this yet.

import * as React from "react";
import { ChevronDownIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";

export type SplitMenuItem = {
  key: string;
  label: string;
  icon?: React.ReactNode;
  onSelect: () => void;
  disabled?: boolean;
  /** Why it is disabled, said under the label ("Choose a repository first"). */
  note?: string;
  /** A rule above this item. */
  separatorBefore?: boolean;
};

/**
 * One accent button that does the usual thing, joined to a menu button that
 * holds the other ways to do it. The two halves are two real buttons, each
 * with its own accessible name.
 */
export function SplitButton({
  label, onClick, icon, menuLabel, menuHeading, items, disabled, loading, tour, className,
}: {
  label: string;
  onClick: () => void;
  icon?: React.ReactNode;
  /** The accessible name of the menu half ("More ways to add"). */
  menuLabel: string;
  menuHeading?: string;
  items: SplitMenuItem[];
  disabled?: boolean;
  loading?: boolean;
  tour?: string;
  className?: string;
}) {
  return (
    <div className={cn("inline-flex", className)} data-tour={tour}>
      <Button
        onClick={onClick}
        disabled={disabled}
        loading={loading}
        className="rounded-r-none"
      >
        {icon}
        {label}
      </Button>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            aria-label={menuLabel}
            className="rounded-l-none border-l border-[var(--color-primary-foreground)]/25 px-2"
          >
            <ChevronDownIcon aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="min-w-[15rem]">
          {menuHeading && (
            <DropdownMenuLabel className="text-xs font-normal text-[var(--color-muted-foreground)]">
              {menuHeading}
            </DropdownMenuLabel>
          )}
          {items.map((item) => (
            <React.Fragment key={item.key}>
              {item.separatorBefore && <DropdownMenuSeparator />}
              {/* An unavailable item stays focusable (aria-disabled, not
                  Radix's `disabled`, which the arrows skip): its note, part
                  of its name, says why, and a keyboard or screen reader user
                  has to reach it to hear that. Choosing it does nothing. */}
              <DropdownMenuItem
                aria-disabled={item.disabled || undefined}
                onSelect={(e) => {
                  if (item.disabled) {
                    e.preventDefault();
                    return;
                  }
                  item.onSelect();
                }}
                className={cn(
                  "items-start gap-2",
                  item.disabled && "cursor-default text-[var(--color-muted-foreground)] focus:text-[var(--color-muted-foreground)]",
                )}
              >
                {item.icon && <span aria-hidden className="mt-0.5 shrink-0 [&_svg]:size-4">{item.icon}</span>}
                <span className="flex min-w-0 flex-col">
                  <span>{item.label}</span>
                  {item.note && (
                    <span className="text-xs text-[var(--color-muted-foreground)]">{item.note}</span>
                  )}
                </span>
              </DropdownMenuItem>
            </React.Fragment>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
