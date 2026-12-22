"use client";

import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import * as m from "motion/react-m";

import { cn } from "@/lib/utils";

/**
 * Lightweight CSS-only tooltip — no Radix, no portal.
 *
 * Renders a wrapping <span aria-label> and shows the label on hover AND
 * keyboard focus (group-hover + group-focus-within), so it stays accessible
 * for keyboard users as long as the child is focusable. While closed the
 * bubble is `display: none`, so it adds nothing to the page's width.
 */
export function Tooltip({
  label,
  side = "top",
  className,
  children,
}: {
  label: string;
  /** Placement of the bubble relative to the child. */
  side?: "top" | "right" | "bottom";
  className?: string;
  children: React.ReactNode;
}) {
  const placement = {
    top: "bottom-full left-1/2 mb-1.5 -translate-x-1/2",
    bottom: "top-full left-1/2 mt-1.5 -translate-x-1/2",
    right: "left-full top-1/2 ml-1.5 -translate-y-1/2",
  }[side];
  return (
    <span aria-label={label} className={cn("group/tip relative inline-flex", className)}>
      {children}
      <span
        role="tooltip"
        className={cn(
          // A nowrap absolute box still counts toward scrollWidth, so a long
          // tooltip made the whole page scroll sideways on a phone — measured
          // at 512px against a 390px viewport on /dependencies. Wrap instead
          // of overflowing, and never exceed the viewport.
          "pointer-events-none absolute z-50 max-w-[calc(100vw-2rem)] text-balance rounded-md border border-[var(--color-border)] sm:whitespace-nowrap",
          "bg-[var(--color-popover)] px-2 py-1 text-2xs text-[var(--color-popover-foreground)]",
          // Closed means not laid out at all. An invisible (opacity-0) box is
          // still a box: a bubble near the right edge added 78px to the page
          // width of /projects at 768px. `display: none` until hover or focus
          // takes it out of scrollWidth.
          //
          // Both fades survive the switch to display. Closing: opacity goes
          // 1 -> 0 while allow-discrete holds `display: block` until the
          // transition ends. Opening: @starting-style gives the first frame
          // after `display: none` an opacity of 0 to fade from. The starting
          // rule carries the same group variant as the open rule, because a
          // bare `starting:opacity-0` (one class) loses on specificity to
          // `group-hover/tip:opacity-100` (class plus :hover) and the bubble
          // would pop in. Measured in Chromium, 20ms samples: in 0.02 ->
          // 0.65 -> 0.92 -> 1, out 0.78 -> 0.35 -> 0.08 -> none.
          "hidden opacity-0 shadow-[var(--shadow-md)] transition-[opacity,display] transition-discrete duration-100",
          "group-hover/tip:block group-hover/tip:opacity-100 group-hover/tip:starting:opacity-0",
          "group-focus-within/tip:block group-focus-within/tip:opacity-100 group-focus-within/tip:starting:opacity-0",
          placement,
        )}
      >
        {label}
      </span>
    </span>
  );
}

/**
 * A tooltip that escapes its container — for the sidebar rail.
 *
 * The CSS one above is an absolutely-positioned child, and the rail is a
 * 48px column with `overflow: hidden` (it has to clip the labels while its
 * width animates), so a bubble meant to hang to the right of an icon was cut
 * off at the column's edge. This one is measured from the trigger and painted
 * into <body>, like the workspace menu, so no ancestor can clip it.
 *
 * Shown on hover and on keyboard focus, never on a touch press: a tap is a
 * navigation, and a bubble that appears under the finger as the page changes
 * is noise. The trigger already carries the same words as its accessible
 * name, so the bubble is decoration for sighted pointer users.
 */
export function FloatingTooltip({
  label,
  shortcut,
  side = "right",
  disabled = false,
  className,
  children,
}: {
  label: string;
  /** The wrapper's layout. `inline-flex` by default; a row that must fill
   *  its column (a sidebar link) passes "flex w-full". */
  className?: string;
  /** Rendered as a <kbd> beside the label, e.g. "⌘B". */
  shortcut?: string;
  side?: "right" | "bottom";
  /** Render the child alone — e.g. while the label is visible anyway. */
  disabled?: boolean;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLSpanElement | null>(null);
  const [at, setAt] = useState<{ top: number; left: number } | null>(null);
  const show = (e: React.PointerEvent | React.FocusEvent) => {
    if ("pointerType" in e && e.pointerType === "touch") return;
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    setAt(side === "right"
      ? { top: r.top + r.height / 2, left: r.right + 8 }
      : { top: r.bottom + 6, left: r.left + r.width / 2 });
  };
  const hide = () => setAt(null);

  if (disabled) return <>{children}</>;
  return (
    <span
      ref={ref}
      className={className ?? "inline-flex"}
      onPointerEnter={show}
      onPointerLeave={hide}
      onFocus={show}
      onBlur={hide}
      onClick={hide}
    >
      {children}
      {at && createPortal(
        // Two boxes: the outer one is placed and centred by CSS, the inner
        // one is animated. One box doing both would have Motion's `x`/`y`
        // overwrite the centring translate on the first frame.
        <span
          style={{ position: "fixed", top: at.top, left: at.left }}
          className={cn(
            "pointer-events-none z-50",
            side === "right" ? "-translate-y-1/2" : "-translate-x-1/2",
          )}
        >
          <m.span
            role="tooltip"
            initial={{ opacity: 0, x: side === "right" ? -4 : 0, y: side === "bottom" ? -2 : 0 }}
            animate={{ opacity: 1, x: 0, y: 0 }}
            transition={{ duration: 0.14, ease: [0.2, 0, 0, 1] }}
            className="flex items-center gap-2 whitespace-nowrap rounded-md border border-[var(--color-border)] bg-[var(--color-popover)] px-2 py-1 text-xs font-medium text-[var(--color-popover-foreground)] shadow-[var(--shadow-md)]"
          >
            {label}
            {shortcut && (
              <kbd className="rounded border border-[var(--color-border)] bg-[var(--color-muted)] px-1 font-sans text-2xs text-[var(--color-muted-foreground)]">
                {shortcut}
              </kbd>
            )}
          </m.span>
        </span>,
        document.body,
      )}
    </span>
  );
}
