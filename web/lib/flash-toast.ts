/**
 * A toast that outlives a full page load.
 *
 * Accepting an invitation ends with `window.location.assign("/dashboard")` on
 * purpose (no cache of the previous workspace carries over), and that load
 * threw away the "Joined …" toast fired just before it. The sentence is kept in
 * sessionStorage instead and shown once by the page that loads next. Session,
 * not local: it belongs to this tab and this moment.
 */

const KEY = "celmis:flash";

type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** Keep `message` for the next page. A storage that refuses (private mode,
 *  quota) loses the toast, never the redirect. */
export function keepFlash(storage: StorageLike, message: string): void {
  try {
    storage.setItem(KEY, message);
  } catch {
    // nothing to keep it in
  }
}

/** The kept message, once: reading it removes it. */
export function takeFlash(storage: StorageLike): string | null {
  try {
    const message = storage.getItem(KEY);
    if (message !== null) storage.removeItem(KEY);
    return message || null;
  } catch {
    return null;
  }
}
