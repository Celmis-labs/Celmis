import type { UserOut } from "@/lib/api";

/** Message key naming how the person signs in. Identity provider first: an
 *  account linked to one is managed there whatever else it also has. */
export function accountMethodKey(
  me: Pick<UserOut, "has_password" | "has_google"> & { has_oidc?: boolean },
): string {
  if (me.has_oidc) return "settings.account.methodSso";
  if (me.has_google && !me.has_password) return "settings.account.methodGoogle";
  return "settings.account.methodPassword";
}

/** The values of the one-line usage summary. Cost in dollars: two decimals
 *  turn $0.0012 into "$0.00", which reads as free. */
export function usageSummaryValues(
  s: { calls: number; cost_usd: number },
  days: number,
): { days: number; calls: number; cost: string } {
  return { days, calls: s.calls, cost: formatCost(s.cost_usd) };
}

export function formatCost(usd: number): string {
  if (usd === 0) return "$0.00";
  if (usd < 0.01) return `$${usd.toFixed(4)}`;
  return `$${usd.toFixed(2)}`;
}
