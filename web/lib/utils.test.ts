import { describe, expect, it } from "vitest";

import { cn } from "./utils";

describe("cn", () => {
  it("treats the named type sizes as sizes, not colours", () => {
    for (const size of ["text-2xs", "text-dense"]) {
      // A colour after a size keeps both.
      expect(cn(size, "text-[var(--color-warning)]")).toBe(`${size} text-[var(--color-warning)]`);
      // A size after a size replaces it, in either direction.
      expect(cn("text-xs", size)).toBe(size);
      expect(cn(size, "text-sm")).toBe("text-sm");
    }
  });

  it("still lets a later colour replace an earlier one", () => {
    expect(cn("text-[var(--color-warning)]", "text-[var(--color-success)]"))
      .toBe("text-[var(--color-success)]");
  });
});
