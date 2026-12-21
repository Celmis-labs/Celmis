import { describe, expect, it } from "vitest";

import { buildSources, extractCitations, sourceHref } from "./sources";

describe("extractCitations", () => {
  it("finds files named as inline code, once each, in order", () => {
    const text = "See `api/refunds.py:13-40` and `app/coupons.py#L9`, again `api/refunds.py:13-40`.";
    expect(extractCitations(text)).toEqual([
      { path: "api/refunds.py", line: "13-40" },
      { path: "app/coupons.py", line: "9" },
    ]);
  });

  it("finds files without a listed extension and well-known bare names", () => {
    const text = "Build with `Makefile`, `Dockerfile:3`, `deploy/app.conf:7` and `lib/x.cls`.";
    expect(extractCitations(text)).toEqual([
      { path: "lib/x.cls", line: null },
      { path: "Makefile", line: null },
      { path: "Dockerfile", line: "3" },
      { path: "deploy/app.conf", line: "7" },
    ].sort((a, b) => text.indexOf(a.path) - text.indexOf(b.path)));
  });

  it("ignores inline code that is not a file", () => {
    expect(extractCitations("call `refund()` then `x = 1`")).toEqual([]);
  });
});

describe("buildSources", () => {
  it("lists cited files first, then files read, then documentation", () => {
    const list = buildSources("Look at `a/b.py:3`.", {
      files_read: ["x/b.py", "c.ts"],
      vault_hits: [{ note_path: "refunds.md", score: 0.9, repo: "org/svc" }],
    });
    expect(list.map((e) => [e.n, e.kind, e.path, e.cited])).toEqual([
      [1, "code", "a/b.py", true],
      [2, "code", "x/b.py", false],
      [3, "code", "c.ts", false],
      [4, "doc", "refunds.md", false],
    ]);
  });

  it("does not repeat a file that is both cited and read", () => {
    const list = buildSources("`src/a.py:1`", { files_read: ["src/a.py"] });
    expect(list).toHaveLength(1);
  });
});

describe("sourceHref", () => {
  it("searches by file name", () => {
    expect(sourceHref({ path: "api/refunds.py" })).toBe("/search?q=refunds.py");
  });
});
