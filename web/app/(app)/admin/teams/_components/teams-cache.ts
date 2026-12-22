import type { QueryClient } from "@tanstack/react-query";

/**
 * The cache after a team is deleted. Invalidating `["teams"]` alone also
 * refetched the deleted team's own queries (`["teams", id, "repos"]`, its
 * members and candidates): each one a 404 and a console error. So the team
 * leaves the cached list at once, its own queries are dropped, and only the
 * rest is asked again.
 */
export function forgetDeletedTeam(
  qc: Pick<QueryClient, "setQueryData" | "removeQueries" | "invalidateQueries">,
  teamId: string,
): void {
  qc.setQueryData<{ id: string }[]>(["teams"], (list) => list?.filter((x) => x.id !== teamId));
  qc.removeQueries({ queryKey: ["teams", teamId] });
  void qc.invalidateQueries({
    queryKey: ["teams"],
    predicate: (q) => q.queryKey[1] !== teamId,
  });
}
