import { describe, expect, it } from "vitest";

import { SearchBoxSync } from "./search-box";

describe("SearchBoxSync", () => {
  it("starts quiet: nothing to write, nothing to show", () => {
    const s = new SearchBoxSync("");
    expect(s.take()).toBeNull();
    expect(s.fromUrl("")).toBeNull();
  });

  it("writes what was typed after the pause, once", () => {
    const s = new SearchBoxSync("");
    s.type("ab");
    s.type("abc");
    expect(s.waiting).toBe(true);
    expect(s.take()).toBe("abc");
    expect(s.waiting).toBe(false);
    expect(s.take()).toBeNull();
  });

  it("does not let a late URL answer overwrite letters typed since", () => {
    const s = new SearchBoxSync("");
    s.type("ab");
    expect(s.take()).toBe("ab");
    s.type("abc"); // typed while the URL for "ab" is still on its way
    expect(s.fromUrl("ab")).toBeNull(); // the late answer must not reach the box
    expect(s.take()).toBe("abc");
    expect(s.fromUrl("abc")).toBeNull(); // the URL agrees with the box
  });

  it("shows an outside change when nothing is waiting (Clear all, Back)", () => {
    const s = new SearchBoxSync("");
    s.type("abc");
    s.take();
    expect(s.fromUrl("abc")).toBeNull();
    expect(s.fromUrl("")).toBe(""); // Clear all
    expect(s.fromUrl("zzz")).toBe("zzz"); // Back
    expect(s.fromUrl("zzz")).toBeNull();
  });

  it("starts from the URL's own value, for a page opened with ?q=", () => {
    const s = new SearchBoxSync("ann");
    expect(s.fromUrl("ann")).toBeNull();
    s.type("anna");
    expect(s.take()).toBe("anna");
  });

  it("does not write a value the URL already holds", () => {
    const s = new SearchBoxSync("ann");
    s.type("anna");
    s.type("ann");
    expect(s.take()).toBeNull();
  });

  it("keeps an outside change that arrives while typing for later", () => {
    const s = new SearchBoxSync("a");
    s.type("ab");
    expect(s.fromUrl("")).toBeNull();
    expect(s.take()).toBe("ab");
  });
});
