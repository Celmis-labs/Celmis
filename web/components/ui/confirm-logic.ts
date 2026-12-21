/** Typed confirmation: the dangerous button stays off until the person has
 *  typed the name of the thing. Surrounding spaces are forgiven, letter case
 *  is not (a repository called `Api` is not `api`). */
export function typedConfirmationMatches(typed: string, expected: string | undefined): boolean {
  if (expected === undefined) return true;
  const want = expected.trim();
  return want.length > 0 && typed.trim() === want;
}
