/**
 * Small rules of the editor-token pages, free of React so node can test them.
 */
import type { RunStatus } from "@/components/ui/status";

/** How a token's state is drawn: live is passed; one that ended on its own
 *  (expired) is out of date; one an administrator ended (revoked) is skipped. */
export function tokenPill(status: string): RunStatus {
  switch (status) {
    case "active":
      return "success";
    case "expired":
      return "stale";
    default:
      return "skipped";
  }
}

/** How a call's outcome is drawn: a refusal is a warning, not a failure. */
export function callPill(status: string): RunStatus {
  switch (status) {
    case "ok":
      return "success";
    case "denied":
      return "partial";
    default:
      return "failed";
  }
}

export type TokenFilters = { q: string; workspace: string; state: string };

/** The tokens that match the search (person's address or id), the workspace
 *  and the state. An empty filter matches everything. */
export function filterTokens<T extends { user_email: string; user_id: string; workspace_id: string; status: string }>(
  rows: readonly T[], f: TokenFilters,
): T[] {
  const needle = f.q.trim().toLowerCase();
  return rows.filter((r) =>
    (!needle || `${r.user_email} ${r.user_id}`.toLowerCase().includes(needle))
    && (!f.workspace || r.workspace_id === f.workspace)
    && (!f.state || r.status === f.state));
}

/** The first `max` entries of a list for a table cell, and how many are left. */
export function previewList<T>(items: readonly T[], max: number): { shown: T[]; more: number } {
  return { shown: items.slice(0, max), more: Math.max(0, items.length - max) };
}

/** The words for a call's outcome, in the interface language. An outcome the
 *  server adds later is shown as it came. */
export function callStatusLabel(t: (key: string) => string, status: string): string {
  switch (status) {
    case "ok":
      return t("mcpTokens.callStatus.ok");
    case "denied":
      return t("mcpTokens.callStatus.denied");
    case "error":
      return t("mcpTokens.callStatus.error");
    default:
      return status;
  }
}
