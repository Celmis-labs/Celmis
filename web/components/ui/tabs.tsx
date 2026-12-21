"use client";
import * as React from "react";
import { cn } from "@/lib/utils";
import { tabDomId, tabKeyTarget } from "@/components/ui/tabs-keys";

interface TabsContextValue {
  value: string;
  setValue: (v: string) => void;
  /** Prefix of the tab and panel ids, so each can name the other. */
  baseId: string;
}

const TabsContext = React.createContext<TabsContextValue | null>(null);

export function Tabs({
  defaultValue,
  value,
  onValueChange,
  children,
  className,
}: {
  defaultValue?: string;
  value?: string;
  onValueChange?: (v: string) => void;
  children: React.ReactNode;
  className?: string;
}) {
  const [internal, setInternal] = React.useState(defaultValue ?? "");
  const baseId = React.useId();
  const current = value ?? internal;
  const setValue = (v: string) => {
    if (value === undefined) setInternal(v);
    onValueChange?.(v);
  };
  return (
    <TabsContext.Provider value={{ value: current, setValue, baseId }}>
      <div className={cn("flex flex-col gap-4", className)}>{children}</div>
    </TabsContext.Provider>
  );
}

export function TabsList({ className, children }: { className?: string; children: React.ReactNode }) {
  const ref = React.useRef<HTMLDivElement>(null);

  // Roving tabindex: the list is ONE stop in the page's Tab order, the selected
  // tab. When no tab is selected (a value that matches none of them) the first
  // one takes the stop, or the list could not be reached by keyboard at all.
  // After every render, because which triggers exist is the children's
  // business and nothing here is told when it changes.
  React.useEffect(() => {
    const tabs = ref.current?.querySelectorAll<HTMLElement>('[role="tab"]');
    if (!tabs?.length) return;
    if (!Array.from(tabs).some((tab) => tab.tabIndex === 0)) tabs[0].tabIndex = 0;
  });

  // Left / Right / Home / End move focus and select with it (automatic
  // activation: a panel here is already in memory, so there is nothing to
  // wait for). With a modifier the key belongs to the browser.
  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    const tabs = Array.from(
      ref.current?.querySelectorAll<HTMLElement>('[role="tab"]:not([disabled])') ?? [],
    );
    const current = tabs.findIndex((tab) => tab === document.activeElement);
    // Only from a tab: a key pressed in something else inside the list is not ours.
    if (current < 0) return;
    const next = tabKeyTarget(e.key, current, tabs.length);
    if (next === null) return;
    e.preventDefault();
    tabs[next].focus();
    tabs[next].click();
  };

  return (
    <div
      ref={ref}
      role="tablist"
      aria-orientation="horizontal"
      onKeyDown={onKeyDown}
      className={cn(
        // The 44px phone target belongs HERE, not on the trigger: a trigger
        // taller than its track paints its active background outside the
        // track, which is exactly what it looked like.
        "inline-flex h-11 items-center justify-center gap-0.5 rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)] p-0.5 text-[var(--color-muted-foreground)] sm:h-9",
        className,
      )}
    >
      {children}
    </div>
  );
}

export function TabsTrigger({
  value,
  children,
  className,
}: {
  value: string;
  children: React.ReactNode;
  className?: string;
}) {
  const ctx = React.useContext(TabsContext);
  if (!ctx) return null;
  const active = ctx.value === value;
  return (
    <button
      type="button"
      role="tab"
      id={tabDomId(ctx.baseId, "tab", value)}
      aria-selected={active}
      // Only the selected tab's panel is in the document, and a reference to
      // an id that is not there is an error, not a hint.
      aria-controls={active ? tabDomId(ctx.baseId, "panel", value) : undefined}
      tabIndex={active ? 0 : -1}
      onClick={() => ctx.setValue(value)}
      className={cn(
        // Fills the track, so the target is the track's height and the
        // active background can never exceed it.
        "inline-flex h-full items-center justify-center whitespace-nowrap rounded-md px-3 py-1 text-sm font-medium transition-[color,background-color,box-shadow] duration-150",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]",
        active
          ? "bg-[var(--color-card)] text-[var(--color-foreground)] shadow-[var(--shadow-sm)] ring-1 ring-[var(--color-border-strong)]/60 dark:bg-[var(--color-selected)]"
          : "hover:text-[var(--color-foreground)]",
        className,
      )}
    >
      {children}
    </button>
  );
}

export function TabsContent({
  value,
  children,
  className,
}: {
  value: string;
  children: React.ReactNode;
  className?: string;
}) {
  const ctx = React.useContext(TabsContext);
  const ref = React.useRef<HTMLDivElement>(null);
  // A panel with nothing in it that takes focus (a paragraph, a table) is
  // itself the stop after the tab list, or Tab would jump past what was just
  // selected. A panel that starts with a form is not: that would be one more
  // press before the first field. Measured after every render, because what a
  // panel holds changes with its data.
  React.useEffect(() => {
    const panel = ref.current;
    if (!panel) return;
    const focusable = panel.querySelector(
      'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), '
      + 'select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    );
    if (focusable) panel.removeAttribute("tabindex");
    else panel.tabIndex = 0;
  });
  if (!ctx || ctx.value !== value) return null;
  return (
    <div
      ref={ref}
      role="tabpanel"
      id={tabDomId(ctx.baseId, "panel", value)}
      aria-labelledby={tabDomId(ctx.baseId, "tab", value)}
      className={cn("mt-2", className)}
    >
      {children}
    </div>
  );
}
