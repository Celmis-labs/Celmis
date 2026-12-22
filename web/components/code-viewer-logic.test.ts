import { describe, expect, it } from "vitest";

import { gutterWidth, highlightSet, languageOf, splitLines, tokenizeLine } from "./code-viewer-logic";

describe("splitLines", () => {
  it("drops the empty line a trailing newline leaves and reads CRLF", () => {
    expect(splitLines("a\nb\n")).toEqual(["a", "b"]);
    expect(splitLines("a\r\nb")).toEqual(["a", "b"]);
    expect(splitLines("")).toEqual([""]);
  });
});

describe("languageOf", () => {
  it("reads the extension of the last segment", () => {
    expect(languageOf("api/users.PY")).toBe("py");
    expect(languageOf("Makefile")).toBe("");
    expect(languageOf(undefined)).toBe("");
  });
});

describe("tokenizeLine", () => {
  it("never loses a character", () => {
    const line = `const x = "a // b" + 42; // done`;
    expect(tokenizeLine(line, "ts").map((t) => t.text).join("")).toBe(line);
  });

  it("finds keywords, strings, numbers and the comment", () => {
    const kinds = tokenizeLine(`return "x" + 7 // end`, "ts").map((t) => t.kind);
    expect(kinds).toEqual(["keyword", "plain", "string", "plain", "number", "plain", "comment"]);
  });

  it("does not take a // inside a string for a comment", () => {
    const tokens = tokenizeLine(`url = "http://x"`, "py");
    expect(tokens.some((t) => t.kind === "comment")).toBe(false);
  });

  it("uses # as the comment in languages that do", () => {
    expect(tokenizeLine("x = 1  # one", "py").at(-1)).toEqual({ kind: "comment", text: "# one" });
    expect(tokenizeLine("x = 1  # one", "ts").some((t) => t.kind === "comment")).toBe(false);
  });

  it("keeps an unterminated string to the end of the line", () => {
    const tokens = tokenizeLine(`say "oops`, "ts");
    expect(tokens.at(-1)).toEqual({ kind: "string", text: `"oops` });
  });

  it("leaves prose uncoloured", () => {
    expect(tokenizeLine(`return "x" // y`, "md")).toEqual([{ kind: "plain", text: `return "x" // y` }]);
  });

  it("leaves a very long line plain", () => {
    const long = "a".repeat(3000);
    expect(tokenizeLine(long)).toEqual([{ kind: "plain", text: long }]);
  });

  it("does not colour digits inside an identifier", () => {
    expect(tokenizeLine("abc123", "ts")).toEqual([{ kind: "plain", text: "abc123" }]);
  });
});

describe("highlightSet", () => {
  it("accepts a list and a range and ignores junk", () => {
    expect([...highlightSet([3, 5, -1, 2.5])]).toEqual([3, 5]);
    expect([...highlightSet({ from: 2, to: 4 })]).toEqual([2, 3, 4]);
    expect(highlightSet(undefined).size).toBe(0);
  });
});

describe("gutterWidth", () => {
  it("fits the last number", () => {
    expect(gutterWidth(1, 9)).toBe(1);
    expect(gutterWidth(1, 10)).toBe(2);
    expect(gutterWidth(95, 10)).toBe(3);
  });
});
