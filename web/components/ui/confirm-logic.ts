/** Typed confirmation: the dangerous button stays off until the person has
 *  typed the name of the thing. Surrounding spaces are forgiven, letter case
 *  is not (a repository called `Api` is not `api`). */
export function typedConfirmationMatches(typed: string, expected: string | undefined): boolean {
  if (expected === undefined) return true;
  const want = expected.trim();
  return want.length > 0 && typed.trim() === want;
}

/** Where focus starts when a confirmation opens. A typed confirmation starts
 *  in its field. A dangerous one starts on Cancel, so a stray Enter cannot
 *  delete anything; a harmless one starts on its button. Drawn in place (the
 *  gallery) it takes no focus at all. */
export function confirmInitialFocus(
  opts: { danger?: boolean; typedConfirmation?: string } | null | undefined,
  inline: boolean,
): "typed" | "cancel" | "confirm" | null {
  if (inline) return null;
  if (opts?.typedConfirmation !== undefined) return "typed";
  return opts?.danger ? "cancel" : "confirm";
}
