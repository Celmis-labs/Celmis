/** Splits typed or pasted text into tags: on commas and line breaks, trimmed,
 *  empties dropped. */
export function splitTags(raw: string): string[] {
  return raw.split(/[,\n]/).map((s) => s.trim()).filter(Boolean);
}

export type AddResult = { tags: string[]; added: string[]; duplicates: string[]; overflow: string[] };

/**
 * Adds what was typed to the list. A tag already in the list (or repeated in
 * the same paste) is ignored and reported in `duplicates`. With `max`, tags
 * past it are left out and reported in `overflow`.
 */
export function addTags(
  current: readonly string[],
  raw: string,
  opts: { caseInsensitive?: boolean; max?: number } = {},
): AddResult {
  const key = (s: string) => (opts.caseInsensitive ? s.toLowerCase() : s);
  const seen = new Set(current.map(key));
  const tags = [...current];
  const added: string[] = [];
  const duplicates: string[] = [];
  const overflow: string[] = [];
  for (const tag of splitTags(raw)) {
    if (seen.has(key(tag))) {
      duplicates.push(tag);
    } else if (opts.max !== undefined && tags.length >= opts.max) {
      overflow.push(tag);
    } else {
      seen.add(key(tag));
      tags.push(tag);
      added.push(tag);
    }
  }
  return { tags, added, duplicates, overflow };
}

export function removeTag(current: readonly string[], tag: string): string[] {
  return current.filter((t) => t !== tag);
}

export function removeLast(current: readonly string[]): string[] {
  return current.slice(0, -1);
}

export type TagKeyAction = "add" | "removeLast" | "none";

/**
 * What a key press in the input does. Enter and comma add what is typed (an
 * Enter on an empty box is left alone, so the form around it can submit);
 * Backspace on an empty box removes the last tag. Nothing happens while an
 * input method is composing a character.
 */
export function tagKeyAction(key: string, typed: string, composing: boolean): TagKeyAction {
  if (composing) return "none";
  if ((key === "Enter" || key === ",") && typed.trim() !== "") return "add";
  if (key === "Backspace" && typed === "") return "removeLast";
  return "none";
}
