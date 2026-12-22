import { describe, expect, it } from "vitest";

import { asksForUnruled } from "./unruled-notice";

describe("asksForUnruled", () => {
  it("asks for an owner or admin of the workspace", () => {
    expect(asksForUnruled("tok", true)).toBe(true);
  });

  it("does not ask for a member or an editor, whom the API refuses", () => {
    expect(asksForUnruled("tok", false)).toBe(false);
  });

  it("does not ask while the role is still loading", () => {
    expect(asksForUnruled("tok", undefined)).toBe(false);
  });

  it("does not ask without a token", () => {
    expect(asksForUnruled(null, true)).toBe(false);
  });
});
