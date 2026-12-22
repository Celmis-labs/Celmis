import { describe, expect, it } from "vitest";

import { callPill, filterTokens, previewList, tokenPill } from "./token-logic";

const rows = [
  { user_email: "ann@acme.io", user_id: "u1", workspace_id: "w1", status: "active" },
  { user_email: "bob@acme.io", user_id: "u2", workspace_id: "w2", status: "expired" },
  { user_email: "", user_id: "u3-anna", workspace_id: "w1", status: "revoked" },
];

describe("editor token rules", () => {
  it("draws each state and outcome in its own pill", () => {
    expect(tokenPill("active")).toBe("success");
    expect(tokenPill("expired")).toBe("stale");
    expect(tokenPill("revoked")).toBe("skipped");
    expect(callPill("ok")).toBe("success");
    expect(callPill("denied")).toBe("partial");
    expect(callPill("error")).toBe("failed");
  });

  it("filters by person, workspace and state together", () => {
    expect(filterTokens(rows, { q: "", workspace: "", state: "" })).toHaveLength(3);
    expect(filterTokens(rows, { q: "ANN", workspace: "", state: "" }).map((r) => r.user_id)).toEqual(["u1", "u3-anna"]);
    expect(filterTokens(rows, { q: "", workspace: "w1", state: "revoked" })).toHaveLength(1);
    expect(filterTokens(rows, { q: "nobody", workspace: "", state: "" })).toHaveLength(0);
  });

  it("previews a long list and says how many are left", () => {
    expect(previewList(["a", "b", "c"], 2)).toEqual({ shown: ["a", "b"], more: 1 });
    expect(previewList(["a"], 2)).toEqual({ shown: ["a"], more: 0 });
  });
});
