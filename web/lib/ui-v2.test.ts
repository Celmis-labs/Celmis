import { afterEach, describe, expect, it } from "vitest";

import { parseUiV2Default, resolveUiV2, uiV2OperatorDefault } from "@/lib/ui-v2";

describe("the operator's default for the new navigation", () => {
  const was = process.env.CELMIS_UI_V2;
  afterEach(() => {
    if (was === undefined) delete process.env.CELMIS_UI_V2;
    else process.env.CELMIS_UI_V2 = was;
  });

  it("is read from the runtime variable when asked, not frozen at import", () => {
    delete process.env.CELMIS_UI_V2;
    expect(uiV2OperatorDefault()).toBe(false);
    process.env.CELMIS_UI_V2 = "1";
    expect(uiV2OperatorDefault()).toBe(true);
    process.env.CELMIS_UI_V2 = "0";
    expect(uiV2OperatorDefault()).toBe(false);
  });

  it("does not look at a build-time NEXT_PUBLIC_ variable", () => {
    delete process.env.CELMIS_UI_V2;
    process.env.NEXT_PUBLIC_CELMIS_UI_V2 = "1";
    try {
      expect(uiV2OperatorDefault()).toBe(false);
    } finally {
      delete process.env.NEXT_PUBLIC_CELMIS_UI_V2;
    }
  });

  it("reads 1, true and on, any case, and nothing else", () => {
    for (const on of ["1", "true", "TRUE", " on "]) expect(parseUiV2Default(on)).toBe(true);
    for (const off of [undefined, "", "0", "false", "off", "yes"]) expect(parseUiV2Default(off)).toBe(false);
  });

  it("loses to the person's own cookie, both ways", () => {
    expect(resolveUiV2("off", true)).toBe(false);
    expect(resolveUiV2("on", false)).toBe(true);
    expect(resolveUiV2(undefined, true)).toBe(true);
    expect(resolveUiV2("junk", false)).toBe(false);
  });
});
