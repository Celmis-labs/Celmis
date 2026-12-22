import { describe, expect, it } from "vitest";

import { manageStateOf } from "./use-workspace-role";

const me = (role: string) => ({
  workspaces: [
    { id: "w-1", role } as never,
    { id: "w-2", role: "owner" } as never,
  ],
  active_id: "w-1",
});

describe("manageStateOf", () => {
  it("lets a global admin in before the membership is read", () => {
    expect(manageStateOf(true, { data: undefined, isError: true, error: new Error("x") }))
      .toEqual({ canManage: true, failed: false, error: null });
  });

  it("is undefined, not failed, while the membership loads", () => {
    expect(manageStateOf(false, { data: undefined, isError: false, error: null }))
      .toEqual({ canManage: undefined, failed: false, error: null });
  });

  it("says the membership could not be read instead of loading for ever", () => {
    const error = new Error("502");
    expect(manageStateOf(false, { data: undefined, isError: true, error }))
      .toEqual({ canManage: undefined, failed: true, error });
  });

  it("goes by the role in the active workspace", () => {
    for (const [role, allowed] of [["owner", true], ["admin", true], ["editor", false], ["member", false]] as const) {
      expect(manageStateOf(false, { data: me(role), isError: false, error: null }).canManage).toBe(allowed);
    }
  });
});
