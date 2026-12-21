import { cn } from "@/lib/utils";

/** "123 / 2000", turning to a warning colour near the limit. Announced
 *  politely only once it is close, so typing is not narrated. (Moved here
 *  from the review settings, look unchanged; `Meter` is the bar form of the
 *  same idea.) */
export function CharCount({ count, max }: { count: number; max: number }) {
  const near = count > max * 0.9;
  return (
    <span
      aria-live={near ? "polite" : "off"}
      className={cn(
        "tabular-nums text-xs",
        count > max
          ? "text-[var(--color-destructive)]"
          : near
            ? "text-[var(--color-warning)]"
            : "text-[var(--color-muted-foreground)]",
      )}
    >
      {count.toLocaleString()} / {max.toLocaleString()}
    </span>
  );
}
