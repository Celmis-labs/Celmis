/**
 * The pure half of CodeViewer: how text is cut into lines and how a line is
 * cut into coloured runs. No imports, so vitest runs it on its own.
 *
 * The highlighter is deliberately small. It knows strings, comments, numbers
 * and the keywords most languages share, and it never fails: a line it does
 * not understand is returned as one plain run. Colour is never the only
 * carrier of meaning here, the text is the same with or without it.
 */

export type TokenKind = "plain" | "keyword" | "string" | "number" | "comment";
export type Token = { kind: TokenKind; text: string };

const KEYWORDS = new Set([
  "abstract", "as", "async", "await", "break", "case", "catch", "class", "const", "continue",
  "def", "default", "defer", "do", "else", "enum", "export", "extends", "false", "finally",
  "fn", "for", "from", "func", "function", "if", "impl", "import", "in", "interface", "is",
  "let", "match", "new", "nil", "none", "null", "package", "pass", "private", "public",
  "pub", "raise", "return", "self", "static", "struct", "super", "switch", "this", "throw",
  "true", "try", "type", "use", "var", "while", "with", "yield",
]);

/** Languages whose line comment is `#` rather than `//`. */
const HASH_COMMENT = new Set(["py", "python", "rb", "ruby", "sh", "bash", "zsh", "yaml", "yml", "toml", "ini", "conf", "tf", "hcl"]);

/** The language a path suggests: its extension, lower case, or "". */
export function languageOf(path: string | undefined): string {
  if (!path) return "";
  const name = path.split("/").pop() ?? "";
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : "";
}

/** Text as lines. A trailing newline does not add an empty last line. */
export function splitLines(code: string): string[] {
  const lines = code.replace(/\r\n?/g, "\n").split("\n");
  if (lines.length > 1 && lines[lines.length - 1] === "") lines.pop();
  return lines;
}

/** Past this many characters a line is not highlighted: a minified file is
 *  one huge line and a regex pass over it would stall the tab. */
export const HIGHLIGHT_LINE_LIMIT = 2000;

/** Prose and data formats: shown as written, with no colour. */
const UNCOLOURED = new Set(["text", "txt", "md", "markdown", "csv"]);

export function tokenizeLine(line: string, lang = ""): Token[] {
  if (line.length === 0) return [];
  if (UNCOLOURED.has(lang)) return [{ kind: "plain", text: line }];
  if (line.length > HIGHLIGHT_LINE_LIMIT) return [{ kind: "plain", text: line }];
  const hash = HASH_COMMENT.has(lang);
  const out: Token[] = [];
  let plain = "";
  const flush = () => {
    if (plain) out.push({ kind: "plain", text: plain });
    plain = "";
  };
  let i = 0;
  while (i < line.length) {
    const ch = line[i];
    const two = line.slice(i, i + 2);
    if ((hash && ch === "#") || (!hash && two === "//") || (lang === "sql" && two === "--")) {
      flush();
      out.push({ kind: "comment", text: line.slice(i) });
      return out;
    }
    if (ch === '"' || ch === "'" || ch === "`") {
      let j = i + 1;
      while (j < line.length && line[j] !== ch) j += line[j] === "\\" ? 2 : 1;
      const end = Math.min(j + 1, line.length);
      flush();
      out.push({ kind: "string", text: line.slice(i, end) });
      i = end;
      continue;
    }
    if (/[0-9]/.test(ch) && !/[\w$]/.test(line[i - 1] ?? "")) {
      let j = i + 1;
      while (j < line.length && /[0-9a-fA-Fx._]/.test(line[j])) j++;
      flush();
      out.push({ kind: "number", text: line.slice(i, j) });
      i = j;
      continue;
    }
    if (/[A-Za-z_$]/.test(ch)) {
      let j = i + 1;
      while (j < line.length && /[\w$]/.test(line[j])) j++;
      const word = line.slice(i, j);
      if (KEYWORDS.has(word)) {
        flush();
        out.push({ kind: "keyword", text: word });
      } else {
        plain += word;
      }
      i = j;
      continue;
    }
    plain += ch;
    i++;
  }
  flush();
  return out;
}

/** The numbers a highlight spec names, as a set: `[3, 5]` or the range
 *  `{ from: 10, to: 14 }`. Anything else is ignored. */
export function highlightSet(spec: readonly number[] | { from: number; to: number } | undefined): Set<number> {
  const set = new Set<number>();
  if (!spec) return set;
  if (Array.isArray(spec)) {
    for (const n of spec) if (Number.isInteger(n) && n > 0) set.add(n);
    return set;
  }
  const range = spec as { from: number; to: number };
  if (Number.isInteger(range.from) && Number.isInteger(range.to) && range.from > 0) {
    for (let n = range.from; n <= Math.min(range.to, range.from + 5000); n++) set.add(n);
  }
  return set;
}

/** Width, in characters, of the gutter that holds the last line number. */
export function gutterWidth(startLine: number, count: number): number {
  return String(Math.max(startLine + count - 1, 1)).length;
}
