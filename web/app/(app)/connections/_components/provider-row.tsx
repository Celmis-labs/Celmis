// Page-local until the shared ProviderRow (F3) lands; replace then.
"use client";

import { MoreHorizontalIcon } from "lucide-react";
import { useRef, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { StatusPill, type RunStatus } from "@/components/ui/status";
import { cn } from "@/lib/utils";

/**
 * One provider on one row: mark, name, state, one line of detail, one action.
 * Below 768px the action drops under the text, so the row reads as two lines.
 */
export function ProviderRow({
  mark,
  markClassName,
  name,
  status,
  statusLabel,
  detail,
  extra,
  action,
  tour,
  announce,
}: {
  /** The one letter on the mark. */
  mark: string;
  /** Background and text of the mark (a provider colour from the theme). */
  markClassName: string;
  name: string;
  status: RunStatus;
  statusLabel: string;
  /** One line: the account and when, or what the provider is for. */
  detail: ReactNode;
  /** An optional second quiet line (the auto-review webhook). */
  extra?: ReactNode;
  /** The row's button and menu. */
  action?: ReactNode;
  tour?: string;
  /** What a check the person asked for found, said aloud (the row's own
   *  text changes silently). The region is always on the row, so a change
   *  to it is spoken. */
  announce?: string;
}) {
  return (
    <li
      data-tour={tour}
      className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 sm:gap-x-4"
    >
      <span
        aria-hidden
        className={cn(
          "grid size-9 shrink-0 place-items-center rounded-lg text-sm font-semibold",
          markClassName,
        )}
      >
        {mark}
      </span>
      <div className="min-w-0 flex-1 basis-56">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-sm font-semibold">{name}</span>
          <StatusPill status={status} label={statusLabel} icon />
        </div>
        <div className="mt-0.5 break-words text-xs text-[var(--color-muted-foreground)]">
          {detail}
        </div>
        {extra && <div className="mt-1 text-xs text-[var(--color-muted-foreground)]">{extra}</div>}
      </div>
      {action && <div className="flex shrink-0 items-center gap-1 max-sm:ml-[3.25rem]">{action}</div>}
      <p role="status" className="sr-only">{announce ?? ""}</p>
    </li>
  );
}

/** A titled group of rows in one bordered surface. */
export function ProviderGroup({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="space-y-2">
      <h2 className="text-xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">
        {title}
      </h2>
      <ul className="divide-y divide-[var(--color-border)] overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
        {children}
      </ul>
    </section>
  );
}

export type RowMenuItem = {
  label: string;
  icon?: ReactNode;
  /** Gets the menu button, which is where focus should return if the item opens a dialog. */
  onSelect: (trigger: HTMLElement | null) => void;
  danger?: boolean;
  disabled?: boolean;
};

/** The row's overflow menu: a ghost icon button with an accessible name. */
export function RowMenu({ label, items }: { label: string; items: RowMenuItem[] }) {
  const triggerRef = useRef<HTMLButtonElement>(null);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button ref={triggerRef} variant="ghost" size="icon-sm" aria-label={label} title={label}>
          <MoreHorizontalIcon />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="min-w-44">
        {items.map((it, i) => (
          <div key={it.label}>
            {it.danger && i > 0 && <DropdownMenuSeparator />}
            <DropdownMenuItem
              disabled={it.disabled}
              onSelect={() => it.onSelect(triggerRef.current)}
              className={cn(
                "min-h-9 gap-2 [&_svg]:size-4",
                it.danger && "text-[var(--color-destructive)] focus:text-[var(--color-destructive)]",
              )}
            >
              {it.icon}
              {it.label}
            </DropdownMenuItem>
          </div>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
