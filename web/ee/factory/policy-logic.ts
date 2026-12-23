// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/** The checks the policy form makes before a PUT, the server's own ranges
 *  (src/ee/factory/policy.py), so a typo is said under its field. */

/** The server's own rule (src/ee/factory/policy.py): empty, or a code such
 *  as "uk" or "pt-BR". */
const LANGUAGE = /^(|[a-z]{2,3}(-[A-Za-z0-9]{2,8})?)$/;
export const BUDGET_MAX = 100_000;

export function budgetOk(text: string): boolean {
  const n = Number(text);
  return text.trim() !== "" && Number.isFinite(n) && n > 0 && n <= BUDGET_MAX;
}

export function languageOk(text: string): boolean {
  return LANGUAGE.test(text.trim());
}
