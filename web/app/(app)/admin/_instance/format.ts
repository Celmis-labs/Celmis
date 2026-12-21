/**
 * Dates and numbers for the instance pages, in the interface language (not
 * the browser's). Plain functions so they can be tested in node.
 */

function parse(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

function safe(locale: string, opts: Intl.DateTimeFormatOptions, d: Date): string {
  try {
    return new Intl.DateTimeFormat(locale, opts).format(d);
  } catch {
    return new Intl.DateTimeFormat(undefined, opts).format(d);
  }
}

/** "3 Nov 2026, 14:32". Empty or unreadable input gives the dash / the input. */
export function formatWhen(iso: string | null | undefined, locale: string): string {
  if (!iso) return "—";
  const d = parse(iso);
  if (!d) return iso;
  return safe(locale, { dateStyle: "medium", timeStyle: "short" }, d);
}

/** "3 Nov 2026". */
export function formatDay(iso: string | null | undefined, locale: string): string {
  if (!iso) return "—";
  const d = parse(iso);
  if (!d) return iso;
  return safe(locale, { dateStyle: "medium" }, d);
}

/** "5 MB", "812 B": a size in bytes, with the number in the interface language. */
export function formatBytes(bytes: number, locale: string): string {
  const units = ["B", "KB", "MB", "GB"];
  let n = bytes;
  let i = 0;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i += 1;
  }
  let text: string;
  try {
    text = new Intl.NumberFormat(locale, { maximumFractionDigits: i === 0 ? 0 : 1 }).format(n);
  } catch {
    text = String(Math.round(n * 10) / 10);
  }
  return `${text} ${units[i]}`;
}

/** The first letter in capitals, in the interface language ("active" ->
 *  "Active"), for a status word an existing message holds in lower case. */
export function sentenceCase(text: string, locale: string): string {
  if (!text) return text;
  const first = text.charAt(0);
  try {
    return first.toLocaleUpperCase(locale) + text.slice(1);
  } catch {
    return first.toUpperCase() + text.slice(1);
  }
}
