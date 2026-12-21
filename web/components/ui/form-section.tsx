import * as React from "react";

import { cn } from "@/lib/utils";

/**
 * A settings page is a stack of these. At the left the section's heading and
 * one sentence of help (280px); at the right its fields (at most 560px).
 * Below 1024px the two stack. Between sections there is space and a hairline,
 * which `FormSections` provides, so a section never has to know its position.
 */
export function FormSection({
  title, help, children, id, className,
}: {
  title: React.ReactNode;
  /** One sentence: what this group of settings is for. */
  help?: React.ReactNode;
  children: React.ReactNode;
  id?: string;
  className?: string;
}) {
  const auto = React.useId();
  const titleId = `${id ?? `form-section-${auto}`}-title`;
  return (
    <section
      id={id}
      aria-labelledby={titleId}
      className={cn(
        "grid gap-4 border-t border-[var(--color-border)] pt-8 first:border-t-0 first:pt-0 lg:grid-cols-[280px_minmax(0,1fr)] lg:gap-8",
        className,
      )}
    >
      <header className="min-w-0 space-y-1">
        <h2 id={titleId} className="text-lg font-semibold tracking-tight">{title}</h2>
        {help && <p className="text-sm text-[var(--color-muted-foreground)]">{help}</p>}
      </header>
      <div className="min-w-0 max-w-[560px] space-y-5">{children}</div>
    </section>
  );
}

/** The column the sections stand in. */
export function FormSections({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn("space-y-8", className)}>{children}</div>;
}
