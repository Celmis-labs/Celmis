"use client";
import * as React from "react";
import { cn } from "@/lib/utils";
import { countPanel, tabControls, tabDomId, tabKeyTarget, tabStop } from "@/components/ui/tabs-keys";

interface TabsContextValue {
  value: string;
  setValue: (v: string) => void;
  /** Prefix of the tab and panel ids, so each can name the other. */
  baseId: string;
  /** The value of the one tab in the Tab order (tabStop). */
  stop: string;
  /** The tabs' values in document order, as the list last found them. */
  triggers: readonly string[];
  setTriggers: (values: readonly string[]) => void;
  /** The panels mounted now, by value, so a tab points only at a panel that
   *  is there. */
  panels: ReadonlyMap<string, number>;
  /** Called by a panel on mount; returns its unmount. */
  registerPanel: (value: string) => () => void;
}

const TabsContext = React.createContext<TabsContextValue | null>(null);

const sameValues = (a: readonly string[], b: readonly string[]) =>
  a.length === b.length && a.every((v, i) => v === b[i]);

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
  const [triggers, setTriggers] = React.useState<readonly string[]>([]);
  const [panels, setPanels] = React.useState<ReadonlyMap<string, number>>(() => new Map());
  const baseId = React.useId();
  const current = value ?? internal;
  const setValue = (v: string) => {
    if (value === undefined) setInternal(v);
    onValueChange?.(v);
  };
  const registerPanel = React.useCallback((v: string) => {
    setPanels((p) => countPanel(p, v, 1));
    return () => setPanels((p) => countPanel(p, v, -1));
  }, []);
  return (
    <TabsContext.Provider
      value={{
        value: current, setValue, baseId, stop: tabStop(triggers, current),
        triggers, setTriggers, panels, registerPanel,
      }}
    >
      <div className={cn("flex flex-col gap-4", className)}>{children}</div>
    </TabsContext.Provider>
  );
}

export function TabsList({
  className, children, "aria-label": ariaLabel, "aria-labelledby": ariaLabelledBy,
}: {
  className?: string;
  children: React.ReactNode;
  /** What the row of tabs is for, read before the tabs themselves. */
  "aria-label"?: string;
  "aria-labelledby"?: string;
}) {
  const ref = React.useRef<HTMLDivElement>(null);
  const ctx = React.useContext(TabsContext);

  // Roving tabindex: the list is ONE stop in the page's Tab order, the selected
  // tab, or the first when no tab is selected (tabStop). Which tab that is
  // comes from state, never from setting tabIndex by hand: React does not undo
  // a hand-set value, and a first tab that kept it after another was selected
  // made two stops. The tabs are read from the document after every render,
  // because which triggers exist is the children's business and nothing here
  // is told when it changes; state is set only when they did change.
  React.useEffect(() => {
    if (!ctx) return;
    const values = Array.from(
      ref.current?.querySelectorAll<HTMLElement>('[role="tab"]') ?? [],
      (tab) => tab.dataset.value ?? "",
    );
    if (!sameValues(values, ctx.triggers)) ctx.setTriggers(values);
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
      aria-label={ariaLabel}
      aria-labelledby={ariaLabelledBy}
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
      data-value={value}
      aria-selected={active}
      // Every tab names its own panel, once that panel is in the document
      // (tabControls); a page that renders no panels gets no reference.
      aria-controls={tabControls(ctx.baseId, value, ctx.panels)}
      tabIndex={ctx.stop === value ? 0 : -1}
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
  keepMounted = false,
}: {
  value: string;
  children: React.ReactNode;
  className?: string;
  /** Keep the panel's content mounted, hidden, while another tab is
   *  selected: for a panel holding unsaved drafts that must survive a tab
   *  switch. Without it the panel stays in the document, hidden and empty,
   *  so its tab can still name it, and its content is drawn only when it is
   *  the one shown. */
  keepMounted?: boolean;
}) {
  const ctx = React.useContext(TabsContext);
  const ref = React.useRef<HTMLDivElement>(null);
  // Mounted, the panel tells the tabs it exists, whether or not it is the one
  // shown: its tab points at it from then on.
  const registerPanel = ctx?.registerPanel;
  React.useEffect(() => registerPanel?.(value), [registerPanel, value]);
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
  if (!ctx) return null;
  const active = ctx.value === value;
  return (
    <div
      ref={ref}
      role="tabpanel"
      hidden={!active}
      id={tabDomId(ctx.baseId, "panel", value)}
      aria-labelledby={tabDomId(ctx.baseId, "tab", value)}
      className={cn("mt-2", className)}
    >
      {active || keepMounted ? children : null}
    </div>
  );
}
