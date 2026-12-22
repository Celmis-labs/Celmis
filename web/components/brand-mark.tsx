import { cn } from "@/lib/utils";

export function BrandMark({
  className,
  size = "md",
}: {
  className?: string;
  size?: "sm" | "md" | "lg";
}) {
  const dim =
    size === "sm" ? "h-7 w-7 text-sm" : size === "lg" ? "h-12 w-12 text-xl" : "h-9 w-9 text-base";
  return (
    <div
      className={cn(
        // As the design system draws the mark: the accent's soft ground, the
        // text colour made for that ground, the mono face. Not a solid accent
        // tile, which is reserved for the one action of a view.
        "flex items-center justify-center rounded-lg bg-[var(--color-primary-soft)] font-mono font-semibold text-[var(--color-primary-soft-foreground)]",
        dim,
        className,
      )}
      // The monogram is drawn for the eye. Whatever holds it gives the name:
      // the word beside it, or a hidden "Celmis" where it stands alone.
      // "Celmis" as the label of a box that shows "Cl" is a name that does
      // not match what is written (WCAG 2.5.3), and a label on a plain <div>
      // is not read anyway.
      aria-hidden
    >
      Cl
    </div>
  );
}

export function BrandWord({ className }: { className?: string }) {
  return (
    <span className={cn("font-semibold tracking-tight", className)}>Celmis</span>
  );
}
