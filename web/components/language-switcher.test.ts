import { readFileSync } from "node:fs";
import path from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";

/** The source with every comment removed, by the TypeScript scanner and not a
 *  regex, so a comment that says `modal={false}` cannot pass for the code. */
function codeOf(file: string): string {
  const text = readFileSync(file, "utf8");
  const scanner = ts.createScanner(
    ts.ScriptTarget.Latest, /* skipTrivia */ false, ts.LanguageVariant.JSX, text,
  );
  let out = "";
  for (let kind = scanner.scan(); kind !== ts.SyntaxKind.EndOfFileToken; kind = scanner.scan()) {
    if (kind === ts.SyntaxKind.SingleLineCommentTrivia || kind === ts.SyntaxKind.MultiLineCommentTrivia) {
      continue;
    }
    out += scanner.getTokenText();
  }
  return out;
}

describe("LanguageSwitcher", () => {
  it("opens a non-modal menu, so a press outside it does not close the rail's account menu", () => {
    // A modal Radix menu sets pointer-events: none on the body while open. In
    // the rail's account menu (portaled to the body) a press on the account
    // menu then lands on <html>, which that menu counts as outside, and the
    // whole account menu closes instead of only the language list.
    const code = codeOf(path.join(__dirname, "language-switcher.tsx"));
    const root = /<DropdownMenu(\s[^>]*)?>/.exec(code);
    expect(root, "the <DropdownMenu> element").not.toBeNull();
    expect(root?.[1] ?? "").toMatch(/\bmodal=\{false\}/);
  });
});
