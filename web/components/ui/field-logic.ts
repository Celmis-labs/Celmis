/** Small pure helpers behind Field and its variants. */

/** Ids that tie a control to its hint and error. A control names only what
 *  is on the page: no hint, no id in `aria-describedby`. */
export function fieldIds(base: string, parts: { hint?: boolean; error?: boolean; note?: boolean }) {
  const hint = `${base}-hint`;
  const error = `${base}-error`;
  const note = `${base}-note`;
  const describedBy = [parts.hint ? hint : null, parts.note ? note : null, parts.error ? error : null]
    .filter(Boolean)
    .join(" ");
  return { control: base, hint, error, note, describedBy: describedBy || undefined };
}

function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
}

/** InheritNote shows only when a value differs from what it inherits; an
 *  empty value (null, undefined, "", []) is "not set" and so is the inherited
 *  value, however it was spelled. */
export function differsFromInherited(value: unknown, inherited: unknown): boolean {
  const empty = (v: unknown) => v == null || v === "" || (Array.isArray(v) && v.length === 0);
  if (empty(value) && empty(inherited)) return false;
  return !same(value, inherited);
}

/** Which face a secret field wears: the saved line, or the input. */
export type SecretMode = "saved" | "entering";

export function secretMode(hasSaved: boolean, replacing: boolean): SecretMode {
  return hasSaved && !replacing ? "saved" : "entering";
}

/** The reveal toggle is for checking what was just typed or pasted, so it
 *  exists only while there is something typed. */
export function showRevealToggle(mode: SecretMode, typed: string): boolean {
  return mode === "entering" && typed.length > 0;
}
