/**
 * Whether the command palette is open. Module state and not a React context,
 * so anything can open it — a button in the shell, a page, the tour — with one
 * import and no provider above it:
 *
 *   import { openCommandPalette } from "@/components/command-palette";
 *   <Button onClick={openCommandPalette}>…</Button>
 *
 * The palette itself (command-palette.tsx) is mounted once, in the
 * authenticated layout, and reads this through `useSyncExternalStore`.
 */

let open = false;
/** What had focus when the palette was opened, to give it back on close. */
let opener: HTMLElement | null = null;
const listeners = new Set<() => void>();

function set(next: boolean): void {
  if (open === next) return;
  if (next && typeof document !== "undefined") {
    opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  }
  open = next;
  listeners.forEach((listener) => listener());
}

export function openCommandPalette(): void {
  set(true);
}

export function closeCommandPalette(): void {
  set(false);
}

export function toggleCommandPalette(): void {
  set(!open);
}

export function isCommandPaletteOpen(): boolean {
  return open;
}

/** The element to return focus to, once: a Radix dialog restores focus to its
 *  own trigger button, and this dialog has none (it opens from a shortcut or
 *  a function call), so without this focus would fall to the page body.
 *  Nothing when that element has left the page. */
export function takeCommandPaletteOpener(): HTMLElement | null {
  const el = opener;
  opener = null;
  return el?.isConnected ? el : null;
}

export function subscribeCommandPalette(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
