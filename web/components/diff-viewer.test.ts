import { describe, expect, it } from "vitest";

import { parseUnifiedDiff } from "./diff-viewer";

const GIT = [
  "diff --git a/src/a.py b/src/a.py",
  "index 111..222 100644",
  "--- a/src/a.py",
  "+++ b/src/a.py",
  "@@ -1,3 +1,4 @@ def f():",
  " keep",
  "-old",
  "+new",
  "+extra",
  " tail",
  "\\ No newline at end of file",
  "diff --git a/docs/new.md b/docs/new.md",
  "new file mode 100644",
  "--- /dev/null",
  "+++ b/docs/new.md",
  "@@ -0,0 +1,2 @@",
  "+one",
  "+two",
  "diff --git a/img.png b/img.png",
  "Binary files a/img.png and b/img.png differ",
].join("\n");

describe("parseUnifiedDiff", () => {
  it("reads files, hunks and line numbers", () => {
    const files = parseUnifiedDiff(GIT);
    expect(files.map((f) => f.path)).toEqual(["src/a.py", "docs/new.md", "img.png"]);
    const a = files[0];
    expect([a.added, a.removed, a.status]).toEqual([2, 1, "modified"]);
    expect(a.hunks[0].lines.map((l) => [l.kind, l.oldNo, l.newNo])).toEqual([
      ["ctx", 1, 1], ["del", 2, null], ["add", null, 2], ["add", null, 3], ["ctx", 3, 4],
    ]);
  });

  it("marks added files and binary files", () => {
    const files = parseUnifiedDiff(GIT);
    expect(files[1].status).toBe("added");
    expect(files[1].hunks[0].lines.map((l) => l.newNo)).toEqual([1, 2]);
    expect(files[2].binary).toBe(true);
  });

  it("does not take a removed line that looks like a header for a header", () => {
    const text = [
      "diff --git a/x.sql b/x.sql",
      "--- a/x.sql",
      "+++ b/x.sql",
      "@@ -1,2 +1,2 @@",
      "--- a comment",
      "+++ b comment",
      " same",
    ].join("\n");
    const [f] = parseUnifiedDiff(text);
    expect(f.hunks[0].lines.map((l) => l.kind)).toEqual(["del", "add", "ctx"]);
    expect(f.removed).toBe(1);
  });

  it("reads a plain unified diff with no git header", () => {
    const text = ["--- a/z.txt", "+++ b/z.txt", "@@ -1 +1 @@", "-a", "+b"].join("\n");
    const files = parseUnifiedDiff(text);
    expect(files).toHaveLength(1);
    expect(files[0].path).toBe("z.txt");
    expect([files[0].added, files[0].removed]).toEqual([1, 1]);
  });

  it("survives a truncated diff and an empty one", () => {
    expect(parseUnifiedDiff("")).toEqual([]);
    const cut = ["diff --git a/x b/x", "--- a/x", "+++ b/x", "@@ -1,9 +1,9 @@", " a", "+b"].join("\n");
    expect(parseUnifiedDiff(cut)[0].hunks[0].lines).toHaveLength(2);
  });
});
