/**
 * Fills a message with its values: `{name}` placeholders, and the plural
 * part of ICU MessageFormat for a count.
 *
 *   "{used} of {limit, plural, one {# task} other {# tasks}} used"
 *
 * A plural block picks the form by the language's own rules
 * (`Intl.PluralRules`, CLDR), so Ukrainian gets one / few / many, Japanese
 * only other, and English one / other. `#` inside a form is the count, and a
 * form may hold `{name}` placeholders of its own. An exact match (`=0 {…}`)
 * wins over the category. A category the message leaves out falls back to
 * `other`, as in ICU.
 *
 * Only `plural` is understood. A message with no plural block is filled
 * exactly as before: `{name}` with no value stays `{name}` on screen, and a
 * brace that is neither is printed as written.
 */

export type Vars = Record<string, string | number>;

const rulesCache = new Map<string, Intl.PluralRules>();

function rules(locale: string): Intl.PluralRules {
  let r = rulesCache.get(locale);
  if (!r) {
    r = new Intl.PluralRules(locale);
    rulesCache.set(locale, r);
  }
  return r;
}

/** The index of the `}` that closes the `{` at `open`, or -1. */
function closing(str: string, open: number): number {
  let depth = 0;
  for (let i = open; i < str.length; i++) {
    if (str[i] === "{") depth++;
    else if (str[i] === "}" && --depth === 0) return i;
  }
  return -1;
}

const NAME = /^\{(\w+)\}$/;
const PLURAL_HEAD = /^\{\s*(\w+)\s*,\s*plural\s*,/;
const OPTION = /^\s*(=\d+|zero|one|two|few|many|other)\s*\{/;

/** The forms of a plural block's body (`one {…} other {…}`), or null when
 *  the body is not a list of forms. */
export function pluralForms(body: string): Map<string, string> | null {
  const forms = new Map<string, string>();
  let rest = body;
  while (rest.trim()) {
    const m = OPTION.exec(rest);
    if (!m) return null;
    const open = m[0].length - 1;
    const end = closing(rest, open);
    if (end < 0) return null;
    forms.set(m[1], rest.slice(open + 1, end));
    rest = rest.slice(end + 1);
  }
  return forms.has("other") ? forms : null;
}

function plural(
  name: string, body: string, vars: Vars, locale: string, whole: string,
): string {
  const forms = pluralForms(body);
  if (!forms || !(name in vars)) return whole;
  const n = Number(vars[name]);
  if (!Number.isFinite(n)) return whole;
  const form = forms.get(`=${n}`) ?? forms.get(rules(locale).select(n)) ?? forms.get("other")!;
  return fill(form, vars, locale, String(vars[name]));
}

function fill(str: string, vars: Vars, locale: string, hash: string | null): string {
  let out = "";
  let i = 0;
  while (i < str.length) {
    const c = str[i];
    if (c === "#" && hash !== null) {
      out += hash;
      i++;
      continue;
    }
    if (c !== "{") {
      out += c;
      i++;
      continue;
    }
    const end = closing(str, i);
    const whole = end < 0 ? "" : str.slice(i, end + 1);
    const simple = NAME.exec(whole);
    const head = simple ? null : PLURAL_HEAD.exec(whole);
    if (simple) {
      const k = simple[1];
      out += k in vars ? String(vars[k]) : whole;
    } else if (head) {
      out += plural(head[1], whole.slice(head[0].length, -1), vars, locale, whole);
    } else {
      // Not ours: print the brace and read on, so a `{name}` inside literal
      // braces is still filled, as it was before plurals.
      out += c;
      i++;
      continue;
    }
    i = end + 1;
  }
  return out;
}

/** `str` with its placeholders and plural blocks filled for `locale`. */
export function formatMessage(str: string, vars: Vars | undefined, locale: string): string {
  if (!vars) return str;
  return fill(str, vars, locale, null);
}
