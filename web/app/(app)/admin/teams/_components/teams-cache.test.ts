import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { forgetDeletedTeam } from "./teams-cache";

describe("forgetDeletedTeam", () => {
  it("drops the deleted team's queries and refreshes the rest", () => {
    const qc = new QueryClient();
    qc.setQueryData(["teams"], [{ id: "a" }, { id: "b" }]);
    qc.setQueryData(["teams", "a", "repos"], [1]);
    qc.setQueryData(["teams", "a", "members"], [1]);
    qc.setQueryData(["teams", "b", "repos"], [1]);

    forgetDeletedTeam(qc, "a");

    expect(qc.getQueryData(["teams"])).toEqual([{ id: "b" }]);
    expect(qc.getQueryState(["teams", "a", "repos"])).toBeUndefined();
    expect(qc.getQueryState(["teams", "a", "members"])).toBeUndefined();
    expect(qc.getQueryState(["teams"])?.isInvalidated).toBe(true);
    expect(qc.getQueryState(["teams", "b", "repos"])?.isInvalidated).toBe(true);
  });
});
