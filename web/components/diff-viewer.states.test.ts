import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { I18nProvider } from "@/lib/i18n";
import en from "@/lib/i18n/messages/en.json";
import { DiffViewer } from "./diff-viewer";

const DIFF = [
  "diff --git a/a.py b/a.py",
  "--- a/a.py",
  "+++ b/a.py",
  "@@ -10,3 +10,4 @@",
  " ten",
  "-old",
  "+eleven",
  "+twelve",
  " tail",
].join("\n");

const msg = en as Record<string, string>;
function html(props: Parameters<typeof DiffViewer>[0]): string {
  return renderToStaticMarkup(createElement(I18nProvider, null, createElement(DiffViewer, props)));
}

describe("DiffViewer states", () => {
  it("shows a busy status while loading", () => {
    const out = html({ diff: null, loading: true });
    expect(out).toContain('aria-busy="true"');
    expect(out).toContain(msg["reviews.diff.loading"]);
  });

  it("shows the reason and a retry when the diff could not be fetched", () => {
    const out = html({ diff: null, error: "boom", onRetry: () => {} });
    expect(out).toContain(msg["reviews.diff.errorTitle"]);
    expect(out).toContain("boom");
    expect(out).toContain(msg["common.retry"]);
  });

  it("says no diff is stored, and that a diff has no files", () => {
    expect(html({ diff: null, available: false })).toContain(msg["reviews.diff.empty"]);
    expect(html({ diff: "", available: true })).toContain(msg["reviews.diff.noFiles"]);
  });

  it("draws the lines of the file with a finding mark in its severity colour", () => {
    const out = html({
      diff: DIFF,
      marks: [{ id: "1", file: "a.py", line: 11, severity: "critical", label: "Crit finding" }],
    });
    expect(out).toContain("twelve");
    expect(out).toContain("Crit finding");
    expect(out).toContain("--color-sev-critical");
    expect(out).not.toContain("--color-sev-warning");
  });

  it("an excerpt of a file that is not in the diff does not borrow another file's lines", () => {
    const out = html({ diff: DIFF, excerpt: { path: "src/untouched.py", line: 11 } });
    expect(out).toContain(msg["reviews.diff.lineOutside"]);
    expect(out).not.toContain("eleven");
    expect(out).not.toContain("a.py");
  });

  it("an excerpt of a file in the diff shows the lines around its line", () => {
    const out = html({ diff: DIFF, excerpt: { path: "a.py", line: 11, context: 1 } });
    expect(out).toContain("eleven");
  });
});
