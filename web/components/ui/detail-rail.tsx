"use client";

import * as React from "react";
import { ChevronDownIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n";

/**
 * The right column of an object page: sections headed in small caps, holding
 * a KeyValueList, a timeline, related links. 320px wide from 1024px up.
 * Below that it is a "Details" block under the page header that opens and
 * closes, so the facts do not push the content a screen down.
 */
export function DetailRail({
  title,
  defaultOpen = false,
  children,
  className,
}: {
  /** Names the rail and the block it folds into; "Details" when omitted. */
  title?: string;
  /** Open on a phone at first. */
  defaultOpen?: boolean;
  children: React.ReactNode;
  className?: string;
}) {
  const t = useT();
  const [open, setOpen] = React.useState(defaultOpen);
  const id = React.useId();
  const name = title ?? t("ui.data.detail.title");
  return (
    <aside
      aria-label={name}
      className={cn(
        "min-w-0 rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]",
        "lg:w-80 lg:shrink-0 lg:rounded-none lg:border-0 lg:border-l lg:bg-transparent lg:pl-6",
        className,
      )}
    >
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 rounded-xl px-4 py-3 text-left text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] lg:hidden"
      >
        {name}
        <ChevronDownIcon aria-hidden className={cn("size-4 text-[var(--color-muted-foreground)] transition-transform", open && "rotate-180")} />
      </button>
      <div id={id} className={cn("space-y-6 px-4 pb-4 lg:block lg:p-0", open ? "block" : "hidden")}>
        {children}
      </div>
    </aside>
  );
}

export function DetailRailSection({
  title,
  children,
  className,
}: {
  title: string;
  children: React.ReactNode;
  className?: string;
}) {
  const id = React.useId();
  return (
    <section aria-labelledby={id} className={cn("space-y-2", className)}>
      <h3 id={id} className="text-2xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">
        {title}
      </h3>
      {children}
    </section>
  );
}
