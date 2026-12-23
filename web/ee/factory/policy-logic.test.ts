// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

import { describe, expect, it } from "vitest";

import { budgetOk, languageOk } from "@/ee/factory/policy-logic";

describe("languageOk", () => {
  it("takes empty and a language code", () => {
    for (const v of ["", "uk", "en", "pt-BR", "zh-Hans", " uk "]) expect(languageOk(v)).toBe(true);
  });
  it("refuses a name or a wrong case", () => {
    for (const v of ["Ukrainian", "UK", "u", "pt_BR", "en-"]) expect(languageOk(v)).toBe(false);
  });
});

describe("budgetOk", () => {
  it("takes an amount above 0 up to 100 000", () => {
    for (const v of ["0.5", "2", "100000"]) expect(budgetOk(v)).toBe(true);
  });
  it("refuses empty, zero, negative, too much and text", () => {
    for (const v of ["", " ", "0", "-1", "100000.01", "abc"]) expect(budgetOk(v)).toBe(false);
  });
});
