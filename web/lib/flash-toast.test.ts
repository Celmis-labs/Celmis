import { describe, expect, it } from "vitest";

import { keepFlash, takeFlash } from "@/lib/flash-toast";

function memory(): Storage {
  const data = new Map<string, string>();
  return {
    get length() { return data.size; },
    clear: () => data.clear(),
    key: (i: number) => [...data.keys()][i] ?? null,
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => { data.set(k, v); },
    removeItem: (k: string) => { data.delete(k); },
  };
}

describe("flash toast", () => {
  it("hands the kept message to the next page once", () => {
    const s = memory();
    keepFlash(s, "Joined Acme as Member");
    expect(takeFlash(s)).toBe("Joined Acme as Member");
    expect(takeFlash(s)).toBeNull();
  });
  it("is nothing when nothing was kept", () => {
    expect(takeFlash(memory())).toBeNull();
  });
  it("loses the toast, not the page, when the storage refuses", () => {
    const refusing = {
      getItem: () => { throw new Error("denied"); },
      setItem: () => { throw new Error("denied"); },
      removeItem: () => { throw new Error("denied"); },
    };
    expect(() => keepFlash(refusing, "x")).not.toThrow();
    expect(takeFlash(refusing)).toBeNull();
  });
});
