/** The part of an element this decision reads; a real HTMLElement fits. */
export type FocusCandidate = {
  isConnected: boolean;
  tagName?: string;
  disabled?: boolean;
  hidden?: boolean;
  getAttribute?: (name: string) => string | null;
  focus: () => void;
};

/**
 * Where focus goes when a dialog or sheet closes. Radix only restores focus
 * to a `DialogTrigger`; a dialog opened from state has none, and focus falls
 * to <body>. The element that had focus when the dialog mounted is the
 * opener, so it is the answer, as long as it can still take focus: it was
 * not removed (a deleted row), is not disabled or hidden, and is not the
 * page itself. `null` means leave Radix's default.
 */
export function focusReturnTarget<T extends FocusCandidate>(opener: T | null | undefined): T | null {
  if (!opener || !opener.isConnected) return null;
  const tag = opener.tagName?.toLowerCase();
  if (tag === "body" || tag === "html") return null;
  if (opener.disabled || opener.hidden) return null;
  if (opener.getAttribute?.("aria-disabled") === "true") return null;
  if (opener.getAttribute?.("aria-hidden") === "true") return null;
  return opener;
}
