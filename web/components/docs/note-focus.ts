/**
 * Where focus goes after a note opens on /docs.
 *
 * Opening a note can take away the control that opened it: below lg the
 * contents panel closes around the note button, and the links graph or the
 * changes list is replaced by the note. Focus then falls to the page body and
 * a keyboard user starts again from the top. In that case the note's title
 * takes the focus; when the control is still there (the tree beside the note
 * on a wide screen) focus stays where it is. Pure so it is tested without a DOM.
 */

type FocusTarget = { isConnected: boolean; getClientRects(): { length: number } };

/** True when the focus is gone: on the body, on nothing, or on an element
 *  that was removed or hidden. Anywhere else it was left on purpose. */
export function focusWasLost<T extends FocusTarget>(active: T | null, body: T | null): boolean {
  if (!active || active === body) return true;
  return !active.isConnected || active.getClientRects().length === 0;
}
