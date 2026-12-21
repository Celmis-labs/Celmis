import { describe, expect, it } from "vitest";

import { countActiveFilters, decodeFilters, encodeFilters, hrefWith, withParam } from "@/lib/url-filters";

const schema = {
  q: {},
  status: {},
  sort: { default: "newest" },
  label: { multi: true },
} as const;

describe("decodeFilters", () => {
  it("reads each key of the schema and fills in defaults", () => {
    expect(decodeFilters("q=billing&status=failed", schema)).toEqual({
      q: "billing",
      status: "failed",
      sort: "newest",
      label: [],
    });
  });

  it("accepts a leading ? and a URLSearchParams", () => {
    expect(decodeFilters("?status=failed", schema).status).toBe("failed");
    expect(decodeFilters(new URLSearchParams("status=waiting"), schema).status).toBe("waiting");
  });

  it("reads repeated keys as a list, and one value as a list of one", () => {
    expect(decodeFilters("label=a&label=b", schema).label).toEqual(["a", "b"]);
    expect(decodeFilters("label=a", schema).label).toEqual(["a"]);
  });

  it("ignores keys that are not in the schema and empty values", () => {
    const v = decodeFilters("open=r1&status=&label=", schema);
    expect(v).not.toHaveProperty("open");
    expect(v.status).toBe("");
    expect(v.label).toEqual([]);
  });

  it("keeps characters that need escaping", () => {
    expect(decodeFilters("q=a%26b%20c%2Fd", schema).q).toBe("a&b c/d");
  });
});

describe("encodeFilters", () => {
  it("writes set values and leaves an unfiltered page with a clean URL", () => {
    expect(encodeFilters("", { status: "failed" }, schema)).toBe("status=failed");
    expect(encodeFilters("status=failed", { status: "" }, schema)).toBe("");
    expect(encodeFilters("status=failed", { status: undefined }, schema)).toBe("");
  });

  it("does not write a value equal to its default", () => {
    expect(encodeFilters("sort=findings", { sort: "newest" }, schema)).toBe("");
    expect(encodeFilters("", { sort: "findings" }, schema)).toBe("sort=findings");
  });

  it("keeps parameters it does not own", () => {
    expect(encodeFilters("open=r1&status=failed", { status: "waiting" }, schema)).toBe("open=r1&status=waiting");
    expect(encodeFilters("open=r1", { q: "x" }, schema)).toBe("open=r1&q=x");
  });

  it("changes only the keys it is given", () => {
    expect(encodeFilters("q=a&status=failed", { q: "b" }, schema)).toBe("q=b&status=failed");
  });

  it("writes lists as repeated keys and escapes values", () => {
    expect(encodeFilters("", { label: ["a", "b c"] }, schema)).toBe("label=a&label=b+c");
    expect(encodeFilters("label=a&label=b", { label: [] }, schema)).toBe("");
  });

  it("round-trips through decode", () => {
    const values = { q: "a&b", status: "failed", sort: "findings", label: ["x", "y"] };
    expect(decodeFilters(encodeFilters("", values, schema), schema)).toEqual(values);
  });

  it("drops the page when a filter changes, and keeps it when none did", () => {
    expect(encodeFilters("status=failed&page=4", { status: "waiting" }, schema, ["page"])).toBe("status=waiting");
    expect(encodeFilters("status=failed&page=4", { status: "failed" }, schema, ["page"])).toBe("status=failed&page=4");
    expect(encodeFilters("page=4", { q: "" }, schema, ["page"])).toBe("page=4");
  });
});

describe("withParam", () => {
  it("sets, replaces and removes one parameter without touching the others", () => {
    expect(withParam("status=failed", "open", "r1")).toBe("status=failed&open=r1");
    expect(withParam("open=r1&status=failed", "open", "r2")).toBe("open=r2&status=failed");
    expect(withParam("open=r1&status=failed", "open", null)).toBe("status=failed");
    expect(withParam("open=r1", "open", "")).toBe("");
  });
});

describe("hrefWith", () => {
  it("omits the ? when there is no query", () => {
    expect(hrefWith("/findings", "")).toBe("/findings");
    expect(hrefWith("/findings", "status=failed")).toBe("/findings?status=failed");
  });
});

describe("countActiveFilters", () => {
  it("counts filters that differ from their default", () => {
    expect(countActiveFilters({ status: "failed", sort: "newest", label: ["a"] }, schema)).toBe(2);
    expect(countActiveFilters({}, schema)).toBe(0);
  });

  it("skips the keys it is told to (search, sort)", () => {
    expect(countActiveFilters({ q: "x", status: "failed", sort: "findings" }, schema, ["q", "sort"])).toBe(1);
  });
});

describe("an explicit \"all\" over a non-empty default", () => {
  const sch = { status: { default: "open" }, q: {} } as const;

  it("is written as an empty key and read back as empty", () => {
    const qs = encodeFilters("", { status: "" }, sch);
    expect(qs).toBe("status=");
    expect(decodeFilters(qs, sch).status).toBe("");
  });

  it("still treats an absent key as the default, and the default as no key", () => {
    expect(decodeFilters("", sch).status).toBe("open");
    expect(encodeFilters("status=", { status: "open" }, sch)).toBe("");
  });

  it("does not count \"all\" as an active filter", () => {
    expect(countActiveFilters({ status: "" }, sch)).toBe(0);
    expect(countActiveFilters({ status: "failed" }, sch)).toBe(1);
  });
});

describe("one navigation for several filters", () => {
  const sch = { status: {}, repo: {}, q: {} } as const;

  it("a single patch clears all of them, where one patch per filter from the same query loses all but the last", () => {
    const start = "status=failed&repo=api&open=r1";
    // what useUrlFilters.set does per call: encode from the query it closed over
    const lastWins = encodeFilters(start, { repo: "" }, sch);
    expect(lastWins).toBe("status=failed&open=r1");
    const once = encodeFilters(start, { status: undefined, repo: undefined, q: undefined }, sch);
    expect(once).toBe("open=r1");
  });
});
