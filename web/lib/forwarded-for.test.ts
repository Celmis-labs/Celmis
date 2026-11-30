import { describe, expect, it } from "vitest";

import { forwardedFor } from "./forwarded-for";

const headers = (value: string | null) => ({
  get: (name: string) => (name.toLowerCase() === "x-forwarded-for" ? value : null),
});

describe("forwardedFor", () => {
  it("passes the proxy's header on unchanged", () => {
    expect(forwardedFor(headers("203.0.113.7"))).toBe("203.0.113.7");
    expect(forwardedFor(headers("198.51.100.1, 203.0.113.7"))).toBe("198.51.100.1, 203.0.113.7");
  });

  it("accepts IPv6", () => {
    expect(forwardedFor(headers("2001:db8::1"))).toBe("2001:db8::1");
  });

  it("keeps the last entry, which is the proxy's, in place", () => {
    const many = Array.from({ length: 12 }, (_, i) => `10.0.0.${i + 1}`).join(", ");
    const out = forwardedFor(headers(many))!.split(", ");
    expect(out).toHaveLength(8);
    expect(out.at(-1)).toBe("10.0.0.12");
  });

  it("drops anything that is not an address", () => {
    expect(forwardedFor(headers("evil\r\nX-Other: 1, 203.0.113.7"))).toBe("203.0.113.7");
    expect(forwardedFor(headers("<script>, unknown"))).toBeUndefined();
  });

  it("says nothing when there is no header", () => {
    expect(forwardedFor(headers(null))).toBeUndefined();
    expect(forwardedFor(headers(""))).toBeUndefined();
    expect(forwardedFor(undefined)).toBeUndefined();
  });
});
