import { type ClassValue, clsx } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

/* The two type sizes globals.css adds to the Tailwind scale. tailwind-merge
 * recognises `text-2xs` by its shape, but `text-dense` looks like a colour
 * to it: without this, `cn("text-dense", "text-[var(--color-x)]")` would
 * drop the size, and `cn("text-xs", "text-dense")` would keep both. */
const twMerge = extendTailwindMerge({
  extend: { theme: { text: ["2xs", "dense"] } },
});

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
