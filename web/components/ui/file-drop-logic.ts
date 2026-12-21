export type FileLike = { name: string; size: number; type?: string };

export type FileProblem =
  | { code: "type"; accept: string }
  | { code: "size"; max: number; size: number }
  | { code: "empty" };

/** Does a file satisfy an `accept` string the way <input accept> reads it:
 *  comma-separated extensions (".zip"), exact types ("application/zip") and
 *  wildcards ("image/*"). No `accept` accepts everything. Matching is
 *  case-insensitive. A file with no reported type passes a MIME or wildcard token (the browser
 *  often cannot tell) and is judged by name against extension tokens. */
export function matchesAccept(file: FileLike, accept: string | undefined): boolean {
  const tokens = (accept ?? "").split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);
  if (tokens.length === 0) return true;
  const name = file.name.toLowerCase();
  const type = (file.type ?? "").toLowerCase();
  return tokens.some((tok) => {
    if (tok.startsWith(".")) return name.endsWith(tok);
    // The browser leaves `type` empty for many files (.zip, .md) that the
    // native picker's own filter let through; with nothing to compare, trust it.
    if (type === "") return true;
    if (tok.endsWith("/*")) return type.startsWith(tok.slice(0, -1));
    return type === tok;
  });
}

/** The first thing wrong with a chosen file, or null. Type is checked before
 *  size so a wrong kind of file is not told to be smaller. */
export function validateFile(
  file: FileLike,
  rules: { accept?: string; maxSize?: number },
): FileProblem | null {
  if (!matchesAccept(file, rules.accept)) return { code: "type", accept: rules.accept ?? "" };
  if (file.size === 0) return { code: "empty" };
  if (rules.maxSize !== undefined && file.size > rules.maxSize) {
    return { code: "size", max: rules.maxSize, size: file.size };
  }
  return null;
}

/** "1.4 MB", "820 KB", "12 B": decimal units, one decimal under 10. */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let n = bytes;
  let i = 0;
  while (n >= 1000 && i < units.length - 1) {
    n /= 1000;
    i += 1;
  }
  const text = i === 0 ? String(Math.round(n)) : n < 10 ? n.toFixed(1) : String(Math.round(n));
  return `${text} ${units[i]}`;
}

/** The extensions of an `accept` string for display: ".zip, .tar.gz". Types
 *  and wildcards are dropped, they mean nothing to a person. */
export function acceptExtensions(accept: string | undefined): string[] {
  return (accept ?? "").split(",").map((s) => s.trim()).filter((s) => s.startsWith("."));
}
