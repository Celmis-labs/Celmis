import * as React from "react";

import { cn } from "@/lib/utils";

/**
 * Minimal styled table primitives. The <Table> wrapper adds horizontal
 * scrolling so wide tables never break the page layout.
 */

export function Table({
  className,
  ...props
}: React.ComponentProps<"table">) {
  return (
    // `relative`: the scroll box must be the containing block of what the
    // table holds. A visually hidden header label (sr-only is absolute) with
    // no positioned ancestor was placed against the page, at its spot in the
    // wide table, and gave the whole page a sideways scroll.
    <div className="relative w-full overflow-x-auto">
      <table className={cn("w-full border-collapse text-dense leading-5", className)} {...props} />
    </div>
  );
}

export function THead({
  className,
  ...props
}: React.ComponentProps<"thead">) {
  return <thead className={cn("[&_tr]:border-[var(--color-border-strong)] [&_tr:hover]:bg-transparent", className)} {...props} />;
}

export function TBody({
  className,
  ...props
}: React.ComponentProps<"tbody">) {
  return <tbody className={cn(className)} {...props} />;
}

export function TR({
  className,
  ...props
}: React.ComponentProps<"tr">) {
  return (
    <tr
      className={cn(
        "border-b border-[var(--color-border)] transition-colors duration-150 last:border-0 hover:bg-[var(--color-accent)]/60",
        className,
      )}
      {...props}
    />
  );
}

export function TH({
  className,
  ...props
}: React.ComponentProps<"th">) {
  return (
    <th
      className={cn(
        "h-9 px-2.5 text-left align-middle text-2xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]",
        className,
      )}
      {...props}
    />
  );
}

export function TD({
  className,
  ...props
}: React.ComponentProps<"td">) {
  return <td className={cn("px-2.5 py-2 align-top", className)} {...props} />;
}
